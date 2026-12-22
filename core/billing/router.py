"""Trusted control-plane inputs to Billing. No public request can set a price or payer."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StrictBool, StrictFloat, StrictInt, TypeAdapter, model_validator

from core.billing.model_pricing import (
    MissingCacheEvidence,
    ModelTariff,
    PromptCacheCounts,
    TokenTariff,
)
from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.models.router_key import RouterDailyLimit, RouterProjectId
from core.types import JsonObject, parse_json_object
from core.utils.time import Instant

type Identifier = Annotated[str, Field(min_length=1, max_length=255)]
type Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
type Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
type Counter = Annotated[StrictInt, Field(ge=0, le=2**64 - 1)]

_TARIFF = TypeAdapter(ModelTariff | TokenTariff)
_ZERO = Decimal(0)


class RouterConflictError(Exception):
    """An operation has already been admitted or its immutable binding changed."""

    def __init__(self, operation_id: str, *, changed: bool) -> None:
        self.operation_id: str = operation_id
        self.changed: bool = changed
        super().__init__("operation_conflict" if changed else "operation_already_admitted")


class RouterDailyBudget(StrictBaseModel):
    charged_rub: Money
    held_rub: Money
    remaining_rub: Money | None
    resets_at: Instant

    @staticmethod
    def window(at: datetime) -> tuple[datetime, datetime]:
        if at.tzinfo is None:
            raise ValueError("Expected explicit time zone for Router budget")
        midnight = at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight, midnight + timedelta(days=1)

    @classmethod
    def from_totals(
        cls, limit: Decimal | None, resets_at: datetime, charged: Decimal = _ZERO, held: Decimal = _ZERO,
    ) -> Self:
        return cls(
            charged_rub=charged, held_rub=held, resets_at=resets_at,
            remaining_rub=None if limit is None else max(_ZERO, limit - charged - held),
        )


class RouterProjectLimits(StrictBaseModel):
    project_id: RouterProjectId
    revision: Annotated[StrictInt, Field(ge=0, le=2**31 - 1)]
    managed_daily_limit_rub: RouterDailyLimit | None
    byok_daily_requests: Annotated[StrictInt, Field(gt=0, le=2**31 - 1)] | None


class RouterProjectBudget(RouterProjectLimits):
    managed: RouterDailyBudget
    byok_admissions: Counter
    byok_remaining: Counter | None


class RouterProjectQuotaExceeded(Exception):
    def __init__(self) -> None:
        super().__init__("project_byok_quota_exceeded")


class RouterBinding(StrictBaseModel):
    company_id: Identifier
    user_id: Identifier
    project_id: Identifier
    principal_id: Identifier
    connection_revision: Identifier
    cost_origin: BillingCostOrigin
    free_pool: bool = False
    maximum_usd: Money | None = None
    maximum_token_rub: Money | None = None
    daily_limit_rub: Money | None = None

    @model_validator(mode="after")
    def check_pricing(self) -> Self:
        if self.free_pool:
            if self.cost_origin != "platform" or any(
                v is not None for v in (self.maximum_usd, self.maximum_token_rub, self.daily_limit_rub)
            ):
                raise ValueError("Free pool is a zero-price platform route")
        elif self.cost_origin == "company":
            if any(v is not None for v in (self.maximum_usd, self.maximum_token_rub, self.daily_limit_rub)):
                raise ValueError("BYOK cannot reserve Linnex funds")
        elif (self.maximum_usd is None) == (self.maximum_token_rub is None):
            raise ValueError("Managed requires an approved upper cost bound")
        return self


class RouterAdmission(RouterBinding):
    operation_id: UUID
    request_digest: Digest
    idempotency_digest: Digest | None = None
    endpoint: Identifier
    model_id: Identifier

    previous_scope: Digest | None = None

    def scope_digest(self) -> str:
        key = self.idempotency_digest or str(self.operation_id)
        scope = [self.company_id, self.project_id, self.principal_id, key]
        return hashlib.sha256(json.dumps(scope, separators=(",", ":")).encode()).hexdigest()


class OutputDetails(StrictBaseModel):
    reasoning_tokens: Counter | None = None


class RouterUsage(StrictBaseModel):
    """The normalized receipt emitted by apps/router/src/usage.rs."""

    prompt_tokens: Counter
    completion_tokens: Counter | None = None
    total_tokens: Counter | None = None
    prompt_tokens_details: PromptCacheCounts | None = None
    completion_tokens_details: OutputDetails | None = None
    search_units: Counter | None = None
    cost: Annotated[StrictFloat, Field(ge=0, allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def validate_totals(self) -> Self:
        total = self.prompt_tokens + (self.completion_tokens or 0)
        if total >= 2**64 or self.total_tokens not in (None, total):
            raise ValueError("Inconsistent total tokens")
        if self.prompt_tokens_details is not None:
            self.prompt_tokens_details.validate_prompt(self.prompt_tokens)
        if self.completion_tokens_details is not None:
            reasoning = self.completion_tokens_details.reasoning_tokens
            if reasoning is not None and (self.completion_tokens is None or reasoning > self.completion_tokens):
                raise ValueError("Reasoning exceeds total output")
        return self


class RouterReceipt(StrictBaseModel):
    operation_id: UUID
    outcome: Literal["completed", "rejected", "unknown"]
    usage: RouterUsage | None
    proxy_connect_us: Counter | None = None
    proxy_connect_failed: StrictBool | None = None
    proxy_attempt: Literal["replacement"] | None = None

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        if self.proxy_connect_failed is False or (self.proxy_connect_failed and self.proxy_connect_us is not None):
            raise ValueError("Conflicting proxy observations")
        if self.outcome == "completed" and (self.usage is None or self.proxy_connect_failed):
            raise ValueError("Completion requires usage and a working route")
        if self.outcome == "rejected" and self.usage is not None:
            raise ValueError("Rejected operation cannot have usage")
        return self


class RouterDecision(StrictBaseModel):
    """A trusted provider audit entry. Never accepted from a gateway /finish request."""

    evidence_digest: Digest
    authority_id: Identifier
    connection_revision: Identifier
    request_digest: Digest
    receipt: RouterReceipt

    @model_validator(mode="after")
    def check_final(self) -> Self:
        if (self.receipt.outcome == "unknown" or self.receipt.proxy_connect_failed
                or self.receipt.proxy_connect_us is not None or self.receipt.proxy_attempt is not None):
            raise ValueError("Reconciliation requires a final provider outcome without transport metrics")
        return self


def snapshot(tariff: ModelTariff | TokenTariff) -> JsonObject:
    return parse_json_object(_TARIFF.dump_json(tariff), "router tariff")


def captured_charge(snapshot_data: JsonObject, usage: RouterUsage) -> Decimal | None:
    tariff = _TARIFF.validate_python(snapshot_data)
    if isinstance(tariff, ModelTariff):
        return tariff.charge(usage.cost) if usage.cost is not None else None
    # A new source of charges needs reconciliation, never an implicit pricing switch.
    if usage.cost is not None or usage.search_units or usage.completion_tokens is None:
        return None
    details = usage.prompt_tokens_details or PromptCacheCounts()
    writes = details.cache_write_tokens_details
    try:
        return tariff.charge(
            usage.prompt_tokens, usage.completion_tokens, details.cached_tokens, details.cache_write_tokens,
            write_5m=details.cache_write_5m_tokens, write_1h=details.cache_write_1h_tokens,
            write_30m=writes.ttl_30m_tokens if writes else None, write_12h=writes.ttl_12h_tokens if writes else None,
        )
    except MissingCacheEvidence:
        return None
