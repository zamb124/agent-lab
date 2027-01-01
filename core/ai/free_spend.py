"""Single spend policy for discovery, operator diagnostics and Router admission."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from hashlib import sha256
from typing import Literal
from uuid import uuid4

from httpx2 import HTTPError
from oxyde import atomic
from pydantic import BaseModel, Field, StrictBool

from core.ai.inference import invoke
from core.ai.llm_config import router_connection_id
from core.ai.models import FreeProviderApproval
from core.ai.provider_balances import free_limit_connections
from core.ai.providers import (
    ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
)
from core.config.llm_openai_compat import (
    llm_provider_block,
    provider_is_configured_for_free_pool,
    resolve_provider_api_keys,
    resolve_provider_openai_v1_base_url,
)
from core.config.models import FreeProviderQuota, LLMConfig, ZeroSpendApproval
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.models.router_free_observation import RouterFreeObservation
from core.models.router_operation import RouterOperation
from core.utils.time import Instant, UTCInput, utcnow

logger = get_logger(__name__)

type SpendStatus = Literal["unconfirmed", "expired", "changed", "quota_missing", "confirmed", "automatic"]
_FREE_VARIANT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*/[a-zA-Z0-9][a-zA-Z0-9_.-]*:free")
_DEFAULT_DAILY = {"requesty": 200, "openrouter": 50}


FREE_STATUS_PREFIX = "llm:free:status"


def _proof_ttl(llm: LLMConfig) -> int:
    return min(llm.platform_free_pool.cache_ttl_seconds, 300)


class _Allowance(StrictBaseModel):
    blocked: StrictBool
    limit: int = Field(strict=True, gt=0, le=2**31 - 1)


class _Limits(_Allowance):
    used: int = Field(strict=True, ge=0, le=2**31 - 1)


class _Proof(_Allowance):
    remaining: int = Field(strict=True, ge=0, le=2**31 - 1)
    observed_at: Instant


async def refresh_free_limits(llm: LLMConfig) -> None:
    """Run inside the provider sync lock. A partial response cannot authorize any key."""
    provider = "openrouter"
    connections = free_limit_connections(llm)
    if not connections:
        return
    revision = free_connection_revision(llm, provider)
    start = await RouterOperation.free_observation_time()
    try:
        limits: list[_Limits] = []
        async with asyncio.timeout(25):
            for connection in connections:
                response = await invoke(
                    "balance", {"model": connection.revision}, purpose="free_limits", provider=provider, timeout=20,
                )
                if response.status_code != 200:
                    raise ValueError("Free limits unavailable")
                limits.append(_Limits.model_validate_json(response.content))
    except (ValueError, HTTPError, OSError):
        await RouterFreeObservation.record_free_limits(revision, start, None)
        logger.warning("platform_free_models.limits_unavailable", provider=provider)
        return
    # Keys may share an account. Never add their allowances together.
    proof = _Proof(
        blocked=all(item.blocked for item in limits), observed_at=start,
        limit=min(item.limit for item in limits),
        remaining=min(max(0, item.limit - item.used) for item in limits),
    )
    await RouterFreeObservation.record_free_limits(revision, start, proof.model_dump_json())


class FreeSpendConfirmation(StrictBaseModel):
    hard_limit_verified: StrictBool
    valid_until: UTCInput
    quota: FreeProviderQuota | None = None


class FreeSpendDecision(StrictBaseModel):
    provider: str
    version: str
    confirmation: FreeSpendConfirmation | None


class FreeSpendStatus(BaseModel):
    """Public SYSTEM projection. Never send a credential or the connection revision."""

    version: str
    managed: bool
    key_count: int
    valid_until: Instant | None
    quota: FreeProviderQuota | None
    quota_required: bool
    quota_managed: bool
    spend: SpendStatus
    daily_remaining: int | None = None

    def permits(self, model: str) -> bool:
        if self.spend == "automatic":
            return model == "openrouter/free" or _FREE_VARIANT.fullmatch(model) is not None
        return self.spend == "confirmed"


class FreeSpendPolicy(FreeSpendStatus):
    """Internal admission fields are never exported to the settings page."""

    upstream_wait: int = Field(default=0, exclude=True)
    can_automate: bool = Field(exclude=True)
    approval_id: str | None = Field(default=None, exclude=True)
    observation: Instant | None = Field(default=None, exclude=True)


class FreeSpendError(ValueError):
    """Expected operator validation failure."""


def free_connection_revision(llm: LLMConfig, provider: str) -> str:
    """Bind the attestation to both origins and the complete set of Router connections."""
    block = llm_provider_block(llm, provider)
    if block is None:
        raise ValueError("Missing Free provider")
    identity = [
        provider, resolve_provider_openai_v1_base_url(llm, provider),
        block.model_dump(include={"models_url"}).get("models_url"),
        sorted(router_connection_id(provider, key) for key in resolve_provider_api_keys(llm, provider)),
    ]
    return sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


def _policy(llm: LLMConfig, provider: str, row: FreeProviderApproval | None) -> FreeSpendPolicy:
    pool = llm.platform_free_pool
    configured = provider_is_configured_for_free_pool(llm, provider)
    revision = free_connection_revision(llm, provider) if configured else None
    approval = pool.zero_spend.get(provider)
    managed = approval is not None
    quota = pool.quotas.get(provider)
    quota_managed = quota is not None
    required = provider in ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS or provider in _DEFAULT_DAILY
    if quota is None and provider in _DEFAULT_DAILY:
        quota = FreeProviderQuota(
            requests_per_minute=20, requests_per_day=_DEFAULT_DAILY[provider], project_requests_per_minute=20,
        )
    # A deployment-managed decision is exclusive, including on expiry or key rotation.
    if not managed and row is not None and row.valid_until is not None:
        approval = ZeroSpendApproval(revision=row.revision, valid_until=row.valid_until)
        if not quota_managed and row.quota is not None:
            quota = FreeProviderQuota.model_validate(row.quota)

    status: SpendStatus
    if approval is None or revision is None:
        status = "unconfirmed"
    elif approval.valid_until <= utcnow():
        status = "expired"
    elif approval.revision != revision:
        status = "changed"
    elif required and quota is None:
        status = "quota_missing"
    else:
        status = "confirmed"

    # A stale tab must never approve a different account, quota or a revoked decision.
    identity = [provider, revision, row.change_id if row else None, managed,
                quota.model_dump() if quota_managed and quota else None]
    return FreeSpendPolicy(
        approval_id=row.change_id if row else None,
        can_automate=provider == "openrouter" and row is None and not managed,
        version=sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest(),
        managed=managed, key_count=len(resolve_provider_api_keys(llm, provider)) if configured else 0,
        valid_until=approval.valid_until if approval else None, quota=quota,
        quota_required=required, quota_managed=quota_managed, spend=status,
    )


async def _observe_limits(
    llm: LLMConfig, policies: dict[str, FreeSpendPolicy], *, operation_id: str | None = None,
) -> None:
    configured = [p for p, policy in policies.items() if policy.key_count]
    if not configured:
        return
    for name, seconds in (await RouterOperation.free_pauses(configured)).items():
        policies[name].upstream_wait = seconds
    provider = "openrouter"
    if provider not in configured or not free_limit_connections(llm):
        return
    raw = await RouterFreeObservation.read_free_limits(free_connection_revision(llm, provider))
    if not raw:
        return
    try:
        proof = _Proof.model_validate_json(raw)
    except ValueError:
        return
    expires = proof.observed_at + timedelta(seconds=_proof_ttl(llm))
    now = utcnow()
    if proof.remaining > proof.limit or not proof.observed_at <= now < expires:
        return
    policy = policies[provider]
    policy.observation = proof.observed_at
    # Billing holds the provider lock at final admission. Include concurrent
    # operations since the GET started but never count this operation twice.
    reserved = await RouterOperation.count_free_since(provider, proof.observed_at, exclude=operation_id)
    policy.daily_remaining = max(0, proof.remaining - reserved)
    if not policy.daily_remaining:
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        policy.upstream_wait = max(policy.upstream_wait, int((midnight - now).total_seconds()) + 1)
    if policy.can_automate and proof.blocked:
        policy.spend = "automatic"
        policy.valid_until = expires
        if not policy.quota_managed:
            rpm = min(20, proof.limit)
            policy.quota = FreeProviderQuota(
                requests_per_minute=rpm, requests_per_day=proof.limit, project_requests_per_minute=rpm,
            )


async def free_spend_policies(llm: LLMConfig) -> dict[str, FreeSpendPolicy]:
    providers = PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
    rows = await FreeProviderApproval.get_many([p for p in providers if p not in llm.platform_free_pool.zero_spend])
    policies = {p: _policy(llm, p, rows.get(p)) for p in providers}
    await _observe_limits(llm, policies)
    return policies


async def lock_free_spend_policy(
    llm: LLMConfig, provider: str, *, operation_id: str | None = None,
) -> FreeSpendPolicy:
    """Read after the company lock, inside the admission transaction."""
    if provider == "openrouter" and provider not in llm.platform_free_pool.zero_spend:
        # Serialize first revocation with automatic admission before an approval row exists.
        _ = await Company.lock_by_id(SYSTEM_COMPANY_ID, shared=True)
    row = None if provider in llm.platform_free_pool.zero_spend else await FreeProviderApproval.lock_by_provider(provider, editing=False)
    policy = _policy(llm, provider, row)
    await _observe_limits(llm, {provider: policy}, operation_id=operation_id)
    return policy


async def change_free_spend(llm: LLMConfig, decision: FreeSpendDecision, *, actor_id: str) -> None:
    provider = decision.provider
    if provider not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER or provider in llm.platform_free_pool.zero_spend:
        raise FreeSpendError("provider_not_editable")
    confirmation = decision.confirmation
    async with atomic(using="shared"):
        # Serialize first edits too, before any provider row exists.
        _ = await Company.lock_by_id(SYSTEM_COMPANY_ID)
        row = await FreeProviderApproval.lock_by_provider(provider, editing=True)
        policy = _policy(llm, provider, row)
        if decision.version != policy.version:
            raise FreeSpendError("stale_provider_decision")
        if confirmation is None:
            if row is None and provider == "openrouter" and policy.key_count:
                revision = free_connection_revision(llm, provider)
            elif row is None or row.valid_until is None:
                raise FreeSpendError("no_confirmation_to_revoke")
            else:
                revision = row.revision
        else:
            if not policy.key_count or not confirmation.hard_limit_verified or confirmation.valid_until <= utcnow():
                raise FreeSpendError("provider_verification_required")
            if (policy.quota_required and not policy.quota_managed) != (confirmation.quota is not None):
                raise FreeSpendError("invalid_provider_quota")
            revision = free_connection_revision(llm, provider)
        change = FreeProviderApproval(
            provider=provider, actor_id=actor_id, change_id=str(uuid4()), revision=revision,
            valid_until=confirmation.valid_until if confirmation else None,
            quota=confirmation.quota.model_dump() if confirmation and confirmation.quota else None,
        )
        _ = await FreeProviderApproval.set(change)
    logger.info(
        "platform_free_models.decision", provider=provider, actor_id=actor_id, change_id=change.change_id,
        previous_change_id=row.change_id if row else None, action="confirm" if confirmation else "revoke",
        valid_until=change.valid_until, quota=change.quota,
    )
