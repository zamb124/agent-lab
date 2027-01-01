"""Single spend policy for discovery, operator diagnostics and Router admission."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import Literal
from uuid import uuid4

from oxyde import atomic
from pydantic import BaseModel, StrictBool

from core.ai.llm_config import router_connection_id
from core.ai.models import FreeProviderApproval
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
from core.utils.time import Instant, UTCInput, utcnow

logger = get_logger(__name__)

type SpendStatus = Literal["unconfirmed", "expired", "changed", "quota_missing", "confirmed"]


class FreeSpendConfirmation(StrictBaseModel):
    hard_limit_verified: StrictBool
    valid_until: UTCInput
    quota: FreeProviderQuota | None = None


class FreeSpendDecision(StrictBaseModel):
    provider: str
    version: str
    confirmation: FreeSpendConfirmation | None


class FreeSpendPolicy(BaseModel):
    """Public SYSTEM projection. Never send a credential or the connection revision."""

    version: str
    managed: bool
    key_count: int
    valid_until: Instant | None
    quota: FreeProviderQuota | None
    quota_required: bool
    quota_managed: bool
    spend: SpendStatus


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
    required = provider in ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS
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
        version=sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest(),
        managed=managed, key_count=len(resolve_provider_api_keys(llm, provider)) if configured else 0,
        valid_until=approval.valid_until if approval else None, quota=quota,
        quota_required=required, quota_managed=quota_managed, spend=status,
    )


async def free_spend_policies(llm: LLMConfig) -> dict[str, FreeSpendPolicy]:
    providers = PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
    rows = await FreeProviderApproval.get_many([p for p in providers if p not in llm.platform_free_pool.zero_spend])
    return {p: _policy(llm, p, rows.get(p)) for p in providers}


async def lock_free_spend_policy(llm: LLMConfig, provider: str) -> FreeSpendPolicy:
    """Read after the company lock, inside the admission transaction."""
    row = None if provider in llm.platform_free_pool.zero_spend else await FreeProviderApproval.lock_by_provider(provider, editing=False)
    return _policy(llm, provider, row)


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
            if row is None or row.valid_until is None:
                raise FreeSpendError("no_confirmation_to_revoke")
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
