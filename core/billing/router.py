"""Trusted control-plane inputs to Billing. No public request can set a price or payer."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Annotated, Literal, Self
from uuid import UUID

from linnex_native import (
    MissingCacheEvidence,
    router_scope_digest,
    router_settlement,
    validate_amount,
    validate_totals,
)
from pydantic import (
    BeforeValidator,
    Field,
    StrictBool,
    StrictInt,
    TypeAdapter,
    ValidationInfo,
    model_validator,
)

from core.ai.providers import PROVIDER_INFERENCE, InferenceProvider, InferenceUnitProvider
from core.billing.model_pricing import (
    ModelTariff,
    PromptCacheCounts,
    TokenCharge,
    TokenChargeLine,
    TokenTariff,
    remaining_rub,
    unit_total,
)
from core.config.models import FreeProviderQuota
from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.models.router_key import (
    ModelName,
    RouterDailyLimit,
    RouterKeyId,
    RouterProjectCheck,
    RouterProjectId,
)
from core.pagination import CursorPage
from core.types import JsonObject, JsonValue, parse_json_object
from core.utils.time import Instant

if TYPE_CHECKING:
    from linnex_native import CapturedPrice, Evidence, SettlementAction

type Identifier = Annotated[str, Field(min_length=1, max_length=255)]
type Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
type Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
type Counter = Annotated[StrictInt, Field(ge=0, le=2**64 - 1)]

_TARIFF = TypeAdapter(ModelTariff | TokenTariff)
_ZERO = Decimal(0)


def is_free_local_retrieval(provider: str, endpoint: str) -> bool:
    """Only our own retrieval replicas are free, independent of the model name or tenant."""
    return provider == PROVIDER_INFERENCE and endpoint in ("embeddings", "rerank")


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
            remaining_rub=None if limit is None else max(_ZERO, remaining_rub(limit, charged, held)),
        )


class RouterProjectLimits(StrictBaseModel):
    project_id: RouterProjectId
    revision: Annotated[StrictInt, Field(ge=0, le=2**31 - 1)]
    managed_daily_limit_rub: RouterDailyLimit | None
    byok_daily_requests: Annotated[StrictInt, Field(gt=0, le=2**31 - 1)] | None


class RouterProjectBudget(RouterProjectLimits):
    updated_by: str | None
    updated_at: Instant | None
    managed: RouterDailyBudget
    byok_admissions: Counter
    byok_remaining: Counter | None

    def check(self, origin: BillingCostOrigin, maximum_rub: Decimal | None) -> RouterProjectCheck:
        """Evaluate just the project limit. A USD offer has no confirmed RUB hold until pricing."""
        if origin == "company":
            return "project_byok_quota_exceeded" if self.byok_remaining == 0 else "within_limit"
        if maximum_rub is None:
            return "pending_rate"
        if self.managed.remaining_rub is not None and maximum_rub > self.managed.remaining_rub:
            return "project_daily_limit_exceeded"
        return "within_limit"


class RouterCacheComparison(StrictBaseModel):
    """Same usage at the original ordinary input rate. Never a second charge."""

    without_cache_rub: Money
    difference_rub: Money
    effect: Literal["saving", "premium", "unchanged"]


class RouterCacheWrite(StrictBaseModel):
    lifetime: Literal["5m", "30m", "1h", "12h"]
    tokens: Counter

    @classmethod
    def breakdown(cls, details: PromptCacheCounts | None) -> list[Self]:
        if details is None:
            return []
        writes = details.cache_write_tokens_details
        if writes is not None:
            return [
                cls(lifetime="30m", tokens=writes.ttl_30m_tokens),
                cls(lifetime="12h", tokens=writes.ttl_12h_tokens),
            ]
        result: list[Self] = []
        if details.cache_write_5m_tokens is not None:
            result.append(cls(lifetime="5m", tokens=details.cache_write_5m_tokens))
        if details.cache_write_1h_tokens is not None:
            result.append(cls(lifetime="1h", tokens=details.cache_write_1h_tokens))
        return result


class UsdConversion(StrictBaseModel):
    """Public terms of a captured CBR conversion, shared by quotes and receipts."""

    rate_date: str
    rub_per_usd: Money
    multiplier: Money


class RouterUsdPrice(UsdConversion):
    source: Literal["usd"]
    cost_usd: Money


class RouterTokenPrice(StrictBaseModel):
    source: Literal["tokens"]
    lines: list[TokenChargeLine]
    comparison: RouterCacheComparison | None


class RouterUnitPrice(StrictBaseModel):
    source: InferenceProvider
    units: Counter
    unit_rub: Money

    @property
    def total(self) -> Decimal:
        return unit_total(self.unit_rub, self.units)

    @classmethod
    def from_snapshot(cls, data: JsonObject) -> Self:
        return cls.model_validate({name: data[name] for name in cls.model_fields})


class RouterModelSelection(StrictBaseModel):
    """Public facts at admission. Never reconstruct these from the current catalog."""

    version: ModelName
    provider: ModelName
    position: Annotated[StrictInt, Field(ge=1, le=16)]


class RouterActivityItem(StrictBaseModel):
    """Only display fields. No tariff internals, addresses, credential, caller or content."""

    operation_id: str
    created_at: Instant
    model_id: str
    model_selection: RouterModelSelection | None = None
    endpoint: str
    billing_mode: Literal["byok", "managed"]
    state: Literal["admitted", "settled", "rejected", "reconciliation"]
    charged_rub: Money | None
    held_rub: Money
    prompt_tokens: Counter | None
    completion_tokens: Counter | None
    reasoning_tokens: Counter | None
    search_units: Counter | None
    inference_units: Counter | None
    reconciled: bool
    cached_tokens: Counter | None
    cache_write_tokens: Counter | None
    cache_writes: list[RouterCacheWrite]
    uncached_tokens: Counter | None
    pricing: RouterUsdPrice | RouterTokenPrice | RouterUnitPrice | None
    proxy_replaced: bool
    request_id: str


class RouterProjectActivity(CursorPage[RouterActivityItem]):
    project_id: RouterProjectId
    key_id: RouterKeyId | None = None


class FreeQuotaExceeded(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after: int = retry_after
        super().__init__("free_quota_exceeded")


class RouterProjectQuotaExceeded(Exception):
    def __init__(self) -> None:
        super().__init__("project_byok_quota_exceeded")


class RouterBinding(StrictBaseModel):
    company_id: Identifier
    user_id: Identifier
    project_id: Identifier
    principal_id: Identifier
    connection_revision: Identifier
    model_selection: RouterModelSelection | None = None
    cost_origin: BillingCostOrigin
    inference_units: Counter | None = None
    unit_provider: InferenceUnitProvider = PROVIDER_INFERENCE
    free_provider: Identifier | None = None
    free_quota: FreeProviderQuota | None = None
    maximum_usd: Money | None = None
    maximum_token_rub: Money | None = None
    daily_limit_rub: Money | None = None

    @property
    def free_pool(self) -> bool:
        return self.free_provider is not None

    @model_validator(mode="after")
    def check_pricing(self) -> Self:
        if self.free_quota is not None and not self.free_pool:
            raise ValueError("Free quota requires a Free route")
        if self.inference_units is not None:
            if self.free_pool or (self.cost_origin != "platform" and self.unit_provider == PROVIDER_INFERENCE) or any(
                v is not None for v in (self.maximum_usd, self.maximum_token_rub, self.daily_limit_rub)
            ):
                raise ValueError("Unit pricing cannot be combined with a different tariff")
        elif self.free_pool:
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
    selection_digest: Digest | None = None
    parent_id: UUID | None = None
    model_attempt: Annotated[StrictInt, Field(ge=0, le=3)] = 0

    @property
    def free_local_retrieval(self) -> bool:
        return self.inference_units is not None and is_free_local_retrieval(self.unit_provider, self.endpoint)

    def scope_digest(self, attempt: int | None = None) -> str:
        key = self.idempotency_digest or str(self.parent_id or self.operation_id)
        ordinal = self.model_attempt if attempt is None else attempt
        return router_scope_digest(self.company_id, self.project_id, self.principal_id, key, ordinal)


class OutputDetails(StrictBaseModel):
    reasoning_tokens: Counter | None = None


def _provider_amount(value: JsonValue | Decimal, info: ValidationInfo) -> Decimal:
    # JSON receipts from Router require a number. The database serializer stores
    # Decimal as text so the evidence survives a read without binary rounding.
    if type(value) not in (int, float, Decimal) and not (info.context == "stored" and isinstance(value, str)):
        raise ValueError("Expected numeric provider cost")
    text = str(value)
    validate_amount(text)
    return value if isinstance(value, Decimal) else Decimal(text)


type ProviderAmount = Annotated[Money, BeforeValidator(_provider_amount)]


class RouterUsage(StrictBaseModel):
    """The normalized receipt emitted by apps/router/src/usage.rs."""

    prompt_tokens: Counter
    completion_tokens: Counter | None = None
    total_tokens: Counter | None = None
    prompt_tokens_details: PromptCacheCounts | None = None
    completion_tokens_details: OutputDetails | None = None
    search_units: Counter | None = None
    cost: ProviderAmount | None = None

    @property
    def uncached_tokens(self) -> int | None:
        details = self.prompt_tokens_details
        if details is None or details.cached_tokens is None or details.cache_write_tokens is None:
            return None
        return self.prompt_tokens - details.cached_tokens - details.cache_write_tokens

    @model_validator(mode="after")
    def validate_totals(self) -> Self:
        details = self.completion_tokens_details
        validate_totals(
            self.prompt_tokens, self.completion_tokens, self.total_tokens, details.reasoning_tokens if details else None,
        )
        if self.prompt_tokens_details is not None:
            self.prompt_tokens_details.validate_prompt(self.prompt_tokens)
        return self


class RouterImageUsage(StrictBaseModel):
    """Verified per-image USD receipt without token counters."""

    cost: ProviderAmount


type ProviderUsage = RouterUsage | RouterImageUsage


def _receipt_object(pairs: list[tuple[str, JsonValue | Decimal]]) -> dict[str, JsonValue | Decimal]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate receipt field")
    return data


class RouterReceipt(StrictBaseModel):
    @classmethod
    def from_wire(cls, body: bytes | bytearray) -> Self:
        """Decode vendor prices without passing through a binary float."""
        try:
            return cls.model_validate(json.loads(body, parse_float=Decimal, object_pairs_hook=_receipt_object))
        except (InvalidOperation, RecursionError) as error:
            raise ValueError("Invalid receipt") from error

    operation_id: UUID
    outcome: Literal["completed", "rejected", "unknown"]
    provider_retry_after: int | None = Field(default=None, strict=True, ge=1, le=86400)
    usage: ProviderUsage | None = None
    inference_units: Counter | None = None
    proxy_connect_us: Counter | None = None
    proxy_connect_failed: StrictBool | None = None
    proxy_attempt: Literal["replacement", "not_sent"] | None = None

    def settlement(
        self, origin: str, endpoint: str, held: Decimal, tariff: JsonObject | None,
    ) -> tuple[SettlementAction, Decimal | None]:
        """Project the locked price and the independent receipt onto the shared Billing contract."""
        evidence: Evidence
        if self.usage is not None:
            cost = str(self.usage.cost) if self.usage.cost is not None else None
            evidence = ("image" if isinstance(self.usage, RouterImageUsage) else "tokens", cost, None)
        elif self.inference_units is not None:
            evidence = ("units", None, self.inference_units)
        elif self.provider_retry_after is not None:
            evidence = ("pause", None, self.provider_retry_after)
        else:
            evidence = ("missing", None, None)

        terms: CapturedPrice
        if tariff is None:
            terms = ("byok", None, None)
        elif tariff.get("source") == PROVIDER_INFERENCE:
            local = RouterUnitPrice.from_snapshot(tariff)
            terms = ("units", str(local.unit_rub), local.units)
        elif tariff.get("source") == "platform_free":
            provider = tariff.get("provider")
            terms = ("free", provider if isinstance(provider, str) else "", None)
        else:
            quote = captured_charge(tariff, self.usage) if self.outcome == "completed" and self.usage is not None else None
            terms = ("managed", str(quote) if quote is not None else None, None)
        action, rub = router_settlement(origin, endpoint, str(held), self.outcome, terms, evidence)
        if action == "conflict":
            raise RouterConflictError(str(self.operation_id), changed=True)
        return action, Decimal(rub) if rub is not None else None

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        if self.proxy_attempt == "not_sent" and (
            self.outcome != "rejected" or self.provider_retry_after is not None or self.proxy_connect_us is not None
        ):
            raise ValueError("An unsent request cannot have provider or connection evidence")
        if self.provider_retry_after is not None and (self.outcome != "rejected" or self.proxy_connect_failed):
            raise ValueError("A provider delay requires an upstream rejection")
        if self.proxy_connect_failed is False or (self.proxy_connect_failed and self.proxy_connect_us is not None):
            raise ValueError("Conflicting proxy observations")
        if self.inference_units is not None and (
            self.outcome != "completed" or self.usage is not None
            or self.proxy_connect_failed
        ):
            raise ValueError("Invalid inference receipt")
        if self.outcome == "completed" and self.inference_units is None and (self.usage is None or self.proxy_connect_failed):
            raise ValueError("Completion requires usage and a working route")
        if self.outcome == "rejected" and self.usage is not None:
            raise ValueError("Rejected operation cannot have usage")
        return self


@dataclass(frozen=True, slots=True)
class RouterDelivery:
    """Only transport deliveries carry proof of the exact bytes accepted by Billing."""

    receipt: RouterReceipt
    wire_digest: str | None = None

    @classmethod
    def from_wire(cls, body: bytes | bytearray) -> Self:
        return cls(RouterReceipt.from_wire(body), hashlib.sha256(body).hexdigest())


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


def captured_tariff(snapshot_data: JsonObject) -> ModelTariff | TokenTariff:
    return _TARIFF.validate_python(snapshot_data)


def captured_charge(snapshot_data: JsonObject, usage: ProviderUsage) -> Decimal | None:
    tariff = captured_tariff(snapshot_data)
    if isinstance(tariff, ModelTariff):
        return tariff.charge(usage.cost) if usage.cost is not None else None
    if not isinstance(usage, RouterUsage):
        return None
    quote = _token_charge(tariff, usage)
    return quote.total if quote is not None else None


def _token_charge(tariff: TokenTariff, usage: RouterUsage) -> TokenCharge | None:
    # A new source of charges needs reconciliation, never an implicit pricing switch.
    if usage.cost is not None or usage.search_units or usage.completion_tokens is None:
        return None
    details = usage.prompt_tokens_details or PromptCacheCounts()
    writes = details.cache_write_tokens_details
    try:
        return tariff.quote(
            usage.prompt_tokens, usage.completion_tokens, details.cached_tokens, details.cache_write_tokens,
            write_5m=details.cache_write_5m_tokens, write_1h=details.cache_write_1h_tokens,
            write_30m=writes.ttl_30m_tokens if writes else None, write_12h=writes.ttl_12h_tokens if writes else None,
        )
    except MissingCacheEvidence:
        return None


def settled_pricing(
    snapshot_data: JsonObject | None, usage: ProviderUsage | None, charged: Decimal | None, *, inference_units: int | None = None,
) -> RouterUsdPrice | RouterTokenPrice | RouterUnitPrice | None:
    """Only explain an amount reproduced exactly from the original billing evidence."""
    if not snapshot_data or snapshot_data.get("source") == "platform_free" or charged is None:
        return None
    if inference_units is not None:
        price = RouterUnitPrice.from_snapshot(snapshot_data)
        return price if price.units == inference_units and usage is None and price.total == charged else None
    if usage is None:
        return None
    tariff = captured_tariff(snapshot_data)
    if isinstance(tariff, ModelTariff):
        if usage.cost is None or tariff.charge(usage.cost) != charged:
            return None
        return RouterUsdPrice(
            source="usd", cost_usd=usage.cost, rate_date=tariff.rate_date,
            rub_per_usd=tariff.rub_per_usd, multiplier=tariff.multiplier,
        )
    if not isinstance(usage, RouterUsage):
        return None
    quote = _token_charge(tariff, usage)
    if quote is None or quote.total != charged or usage.completion_tokens is None:
        return None
    comparison = None
    if usage.uncached_tokens is not None:
        baseline = tariff.quote(usage.prompt_tokens, usage.completion_tokens, 0, 0).total
        comparison = RouterCacheComparison(
            without_cache_rub=baseline,
            difference_rub=remaining_rub(baseline, charged).copy_abs(),
            effect="saving" if baseline > charged else "premium" if baseline < charged else "unchanged",
        )
    return RouterTokenPrice(source="tokens", lines=quote.lines, comparison=comparison)
