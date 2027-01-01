"""Provider-neutral free LLM pool built from the shared AI model catalog."""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ValidationError

from core.ai.adapters.catalog_base import AIProviderAdapterError, catalog_error_fields
from core.ai.adapters.model_catalog import create_model_catalog_adapter_registry
from core.ai.adapters.openrouter import OpenRouterModelCatalogAdapter
from core.ai.free_spend import (
    FreeSpendPolicy,
    FreeSpendStatus,
    free_spend_policies,
    lock_free_spend_policy,
    refresh_free_limits,
)
from core.ai.inference_contracts import CHAT_PARAMETERS
from core.ai.llm_config import router_connection_id
from core.ai.model_limits import ModelTokenLimits, positive_tokens
from core.ai.models import AIModelRecord, ArtificialAnalysisIndices, LLMModelScore
from core.ai.models.model_record import CatalogEntry, model_is_blocked
from core.ai.providers import (
    ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS,
    FREE_POOL_CAPABILITIES,
    LINNEX_LLM_FREE_MODEL,
    LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    PROVIDER_INFERENCE,
    AICapability,
    linnex_llms_model_ref,
    provider_display_name,
)
from core.ai.providers.specs import PROVIDER_OPENROUTER
from core.ai.router_network import RouteAvailability, available_route, scoped_proxy
from core.ai.scoring import (
    PlatformModelScoreOverlay,
    attach_artificial_analysis,
    compute_platform_model_score,
    is_pool_aggregator,
    platform_model_score_overlays,
)
from core.clients.redis_client import RedisClient
from core.config.base import BaseSettings
from core.config.llm_openai_compat import (
    provider_is_configured_for_free_pool as llm_provider_is_configured_for_free_pool,
)
from core.config.llm_openai_compat import (
    resolve_provider_openai_v1_base_url,
)
from core.config.models import (
    FreeProviderQuota,
    InferenceChatModelEntry,
    LLMConfig,
    PlatformFreePoolConfig,
    ProxyConfig,
)
from core.context import get_context
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.inference_model import InferenceModel
from core.models.router_operation import RouterOperation
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_json_object,
    require_json_array,
    require_json_object,
)
from core.utils.time import utcnow, utcnow_iso

logger = get_logger(__name__)

PLATFORM_FREE_MODELS_CACHE_KEY = "llm:platform:free_models:v1"
PLATFORM_FREE_MODELS_CACHE_VERSION = 1
PLATFORM_FREE_MODEL_SOURCE = "platform_free"

_FREE_REASON_PRIORITY = {
    "verified_zero_price": 2,
    "account_free_tier": 1,
    "local": 0,
}


@dataclass(frozen=True)
class PlatformFreeModelRecord:
    provider: str
    id: str
    score: float
    context_length: int | None
    supported_parameters: tuple[str, ...]
    input_modalities: tuple[str, ...]
    output_modalities: tuple[str, ...]
    created: int | None = None
    max_tokens: int | None = None
    input_token_limit: int | None = None
    free_reason: str = "verified_zero_price"
    reasoning_mandatory: bool = False
    local_connection: str | None = None

    @property
    def aggregator(self) -> bool:
        return is_pool_aggregator(self.provider, self.id)


# An identity signed by a Router turn. Only Router knows the replica address.
LOCAL_CHAT_ENDPOINT = "inference://local/v1"


@dataclass(frozen=True)
class LocalChat:
    entry: InferenceChatModelEntry
    generation: str

    @property
    def connection(self) -> str:
        return router_connection_id(PROVIDER_INFERENCE, self.generation)

    def record(self) -> PlatformFreeModelRecord:
        return PlatformFreeModelRecord(
            provider=PROVIDER_INFERENCE, id=self.entry.api_model_id, score=0,
            context_length=self.entry.context_length, max_tokens=self.entry.max_tokens,
            input_modalities=("text",), output_modalities=("text",), supported_parameters=CHAT_PARAMETERS,
            free_reason="local", local_connection=self.connection,
        )


async def local_chat(pool: PlatformFreePoolConfig) -> LocalChat | None:
    """Never use a Redis snapshot to authorize a replica or extend a placement lease."""
    if not pool.enabled or not pool.local_fallback:
        return None
    row = await InferenceModel.by_api_model_id(pool.local_fallback)
    if row is None or row.kind != "chat" or not row.routable or not row.generation:
        return None
    try:
        entry = row.to_entry()
    except ValidationError:
        logger.warning("platform_free_models.invalid_local_profile", model=row.api_model_id)
        return None
    if (not isinstance(entry, InferenceChatModelEntry) or entry.api_model_id != pool.local_fallback
            or entry.revision != row.artifact_revision or entry.sha256 != row.artifact_digest):
        return None
    return LocalChat(entry, row.generation)


def _json_str(value: JsonValue | None) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _json_int(value: JsonValue | None) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _free_reason_priority(free_reason: str) -> int:
    if free_reason not in _FREE_REASON_PRIORITY:
        raise ValueError(f"unknown free_reason {free_reason!r}")
    return _FREE_REASON_PRIORITY[free_reason]


def _record_sort_key(record: PlatformFreeModelRecord) -> tuple[bool, bool, float, int, int, int, int, int, str, str]:
    return (
        record.provider != PROVIDER_INFERENCE,
        not record.aggregator,
        record.score,
        record.context_length or 0,
        int("tools" in record.supported_parameters),
        int(
            "structured_outputs" in record.supported_parameters
            or "json_schema" in record.supported_parameters
        ),
        _free_reason_priority(record.free_reason),
        record.created or 0,
        record.provider,
        record.id,
    )


def sort_platform_free_records(
    records: Iterable[PlatformFreeModelRecord],
    *,
    max_candidates: int,
) -> list[PlatformFreeModelRecord]:
    sorted_records = sorted(records, key=_record_sort_key, reverse=True)
    if max_candidates > 0:
        return sorted_records[:max_candidates]
    return sorted_records


def _catalog_record_map(
    catalog_records: Iterable[AIModelRecord],
) -> dict[tuple[str, str], AIModelRecord]:
    return {
        (record.provider, record.model_id): record
        for record in catalog_records
    }


type FreeRoute = RouteAvailability | Literal["not_configured"]


class FreeProviderDiagnostics(FreeSpendStatus):
    route: FreeRoute
    eligible: int
    charge_review: int
    expired: int
    privacy_blocked: int
    quota_wait_seconds: int


def _pool_route(llm: LLMConfig, proxy: ProxyConfig, provider: str) -> FreeRoute:
    if not llm_provider_is_configured_for_free_pool(llm, provider):
        return "not_configured"
    endpoint = resolve_provider_openai_v1_base_url(llm, provider)
    return available_route(proxy, provider, endpoint)


def eligible_for_free_pool(llm: LLMConfig, proxy: ProxyConfig, provider: str, policy: FreeSpendPolicy) -> bool:
    return (
        llm.platform_free_pool.enabled and _pool_route(llm, proxy, provider) in ("direct", "direct_then_proxy", "proxy_then_direct", "proxy")
        and policy.spend in ("confirmed", "automatic")
    )


def _permits_data_use(pool: PlatformFreePoolConfig, payload: JsonObject) -> bool:
    limit = pool.max_retention_days
    if pool.allow_training and limit is None:
        return True
    metadata = payload.get("provider_metadata")
    if not isinstance(metadata, dict):
        return False
    if not pool.allow_training and metadata.get("data_used_for_training") is not False:
        return False
    if limit is None:
        return True
    retained = metadata.get("data_retention")
    days = metadata.get("data_retention_days")
    if retained is False:
        return days is None or (type(days) is int and days == 0)
    return retained is True and type(days) is int and 0 < days <= limit


def compute_platform_free_record_scores(
    records: Iterable[PlatformFreeModelRecord],
    *,
    catalog_records: Iterable[AIModelRecord],
    overlays: Mapping[tuple[str, str], PlatformModelScoreOverlay] | None,
) -> list[PlatformFreeModelRecord]:
    catalog_by_key = _catalog_record_map(catalog_records)
    overlay_map = overlays or {}
    scored: list[PlatformFreeModelRecord] = []
    for record in records:
        overlay = overlay_map.get((record.provider, record.id))
        if overlay is not None and not overlay.enabled:
            continue
        catalog_record = catalog_by_key.get((record.provider, record.id))
        if catalog_record is None:
            raise ValueError(
                f"free-pool record {record.provider}:{record.id} is missing from the catalog"
            )
        computed = compute_platform_model_score(
            catalog_record,
            AICapability.LLM_CHAT,
            overlay=overlay,
        )
        scored.append(replace(record, score=float(computed.score)))
    return scored


def sort_provider_free_records(
    records: Iterable[PlatformFreeModelRecord],
    *,
    max_candidates: int,
    include_provider_router_as_last: bool,
) -> list[PlatformFreeModelRecord]:
    concrete: list[PlatformFreeModelRecord] = []
    aggregator = None
    for record in records:
        if record.aggregator:
            aggregator = record
        else:
            concrete.append(record)
    result = sort_platform_free_records(concrete, max_candidates=max_candidates)
    if include_provider_router_as_last and aggregator is not None:
        result.append(aggregator)
    return result


def platform_free_model_policy_for_provider(provider: str) -> str:
    policy = LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER.get(provider)
    if policy is None:
        raise ValueError(f"provider {provider!r} has no free-model discovery policy")
    return policy


def _text_chat_record(record: AIModelRecord | CatalogEntry) -> bool:
    return AICapability.LLM_CHAT in record.capabilities and all(
        not modalities or any(value.lower() == "text" for value in modalities)
        for modalities in (record.input_modalities, record.output_modalities)
    )


def platform_free_record_from_model_record(
    record: AIModelRecord,
    *,
    free_reason: str,
) -> PlatformFreeModelRecord:
    limits = ModelTokenLimits.from_catalog(record.payload, provider=record.provider, window=record.context_length)
    reasoning = record.payload.get("reasoning")
    return PlatformFreeModelRecord(
        reasoning_mandatory=isinstance(reasoning, dict) and reasoning.get("mandatory") is True,
        provider=record.provider,
        id=record.model_id,
        score=0.0,
        context_length=limits.window,
        max_tokens=limits.output, input_token_limit=limits.input,
        supported_parameters=tuple(sorted(record.supported_parameters)),
        input_modalities=tuple(sorted(record.input_modalities)),
        output_modalities=tuple(sorted(record.output_modalities)),
        created=record.created,
        free_reason=free_reason,
    )


def _pool_reason(provider: str) -> str | None:
    if provider not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS:
        return None
    return "account_free_tier" if provider in ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS else "verified_zero_price"


def _price_expired(record: AIModelRecord | CatalogEntry, now: datetime, pool: PlatformFreePoolConfig) -> bool:
    return record.last_seen_at is None or not 0 <= (now - record.last_seen_at).total_seconds() < pool.cache_ttl_seconds


type PriceBlock = Literal["charge_review", "price_expired", "price_unverified"]


def _price_block(
    record: AIModelRecord | CatalogEntry, *, now: datetime | None, pool: PlatformFreePoolConfig,
) -> PriceBlock | None:
    if record.free_policy == "charge_review":
        return "charge_review"
    if record.provider == "requesty" and record.model_id.startswith("policy/"):
        return "price_unverified"
    # A quota does not turn an explicitly priced or conflicting tariff into a free one.
    if record.is_free is False or record.free_reason not in (None, "zero_price_catalog", _pool_reason(record.provider)):
        return "price_unverified"
    if record.provider not in ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS and record.is_free is not True:
        return "price_unverified"
    return "price_expired" if now is not None and _price_expired(record, now, pool) else None


def _free_reason_for_catalog_record(
    record: AIModelRecord | CatalogEntry, llm: LLMConfig, *, now: datetime | None,
) -> str | None:
    """One tariff and capability check. Only pre-publication scoring lacks a database timestamp."""
    pool = llm.platform_free_pool
    reason = _pool_reason(record.provider)
    if reason is None or model_is_blocked(record.availability_status) or not _text_chat_record(record):
        return None
    if positive_tokens(record.context_length) is None or not _permits_data_use(pool, record.payload):
        return None
    if reason == "account_free_tier" and not llm_provider_is_configured_for_free_pool(llm, record.provider):
        return None
    return reason if _price_block(record, now=now, pool=pool) is None else None


async def lock_free_candidate(llm: LLMConfig, provider: str, model: str, policy: FreeSpendPolicy) -> bool:
    """Keep the live catalog row stable until the Router grant commits."""
    row = await AIModelRecord.lock_free_candidate(provider, model)
    return row is not None and policy.permits(model) and _free_reason_for_catalog_record(row, llm, now=utcnow()) is not None


def platform_free_records_from_model_records(
    records: Iterable[AIModelRecord],
    *,
    settings: BaseSettings,
    observed_at: datetime | None = None,
) -> list[PlatformFreeModelRecord]:
    free_records: list[PlatformFreeModelRecord] = []
    for record in records:
        free_reason = _free_reason_for_catalog_record(record, settings.llm, now=observed_at)
        if free_reason is None:
            continue
        free_records.append(
            platform_free_record_from_model_record(record, free_reason=free_reason)
        )
    return free_records


async def fetch_artificial_analysis_indices(
    settings: BaseSettings,
) -> dict[str, ArtificialAnalysisIndices]:
    registry = create_model_catalog_adapter_registry(settings)
    if not registry.has(PROVIDER_OPENROUTER):
        raise ValueError('openrouter adapter is missing from the registry')
    adapter = registry.get(PROVIDER_OPENROUTER)
    if not adapter.is_configured():
        return {}
    proxy = await scoped_proxy(settings.proxy)
    endpoint = resolve_provider_openai_v1_base_url(settings.llm, PROVIDER_OPENROUTER)
    if available_route(proxy, PROVIDER_OPENROUTER, endpoint) in ("blocked", "no_proxy"):
        return {}
    if not isinstance(adapter, OpenRouterModelCatalogAdapter):
        raise TypeError("openrouter registry entry must be OpenRouterModelCatalogAdapter")
    try:
        return await adapter.list_artificial_analysis()
    except (AIProviderAdapterError, TimeoutError, ValueError) as error:
        # Ratings are optional. A failed benchmark never validates a tariff or clears stored scores.
        logger.warning("platform_free_models.benchmarks_unavailable", **catalog_error_fields(error))
        return {}


async def persist_catalog_artificial_analysis(
    records: Sequence[AIModelRecord],
) -> None:
    for record in records:
        if record.artificial_analysis is None:
            continue
        _ = await record.save(update_fields=["artificial_analysis"])


@dataclass(frozen=True, slots=True)
class FreePoolSnapshot:
    catalog: dict[tuple[str, str], AIModelRecord]
    records: list[PlatformFreeModelRecord]
    policies: dict[str, FreeSpendPolicy]


async def fetch_platform_free_pool(
    settings: BaseSettings,
    *,
    redis: RedisClient,
    overlays: Mapping[tuple[str, str], PlatformModelScoreOverlay] | None = None,
    artificial_analysis: Mapping[str, ArtificialAnalysisIndices] | None = None,
    persist_artificial_analysis: bool = False,
    include_inactive_catalog: bool = False,
) -> FreePoolSnapshot:
    """Build the pool and its catalog from the same reads, even during a refresh."""
    catalog: dict[tuple[str, str], AIModelRecord] = {}
    pool_config = settings.llm.platform_free_pool
    all_records: list[PlatformFreeModelRecord] = []
    proxy = await scoped_proxy(settings.proxy)
    policies = await free_spend_policies(settings.llm, redis)
    for provider_slug in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER:
        active = eligible_for_free_pool(settings.llm, proxy, provider_slug, policies[provider_slug])
        if not active and not include_inactive_catalog:
            logger.info("platform_free_models.provider_excluded", provider=provider_slug)
            continue
        catalog_records = await AIModelRecord.list_unordered_by_provider_and_capability(
            provider_slug,
            AICapability.LLM_CHAT,
        )
        if not active:
            catalog.update(_catalog_record_map(catalog_records))
            continue
        if artificial_analysis:
            enriched = attach_artificial_analysis(catalog_records, artificial_analysis)
            if persist_artificial_analysis:
                await persist_catalog_artificial_analysis([
                    after for before, after in zip(catalog_records, enriched, strict=True)
                    if before.artificial_analysis != after.artificial_analysis
                ])
            catalog_records = enriched
        catalog.update(_catalog_record_map(catalog_records))
        # Stale leaders must not crowd fresh models out of the per-provider limit.
        now = utcnow()
        provider_records = platform_free_records_from_model_records(
            (row for row in catalog_records if policies[provider_slug].permits(row.model_id)),
            settings=settings, observed_at=now,
        )
        provider_records = compute_platform_free_record_scores(
            provider_records,
            catalog_records=catalog_records,
            overlays=overlays,
        )
        provider_records = sort_provider_free_records(
            provider_records,
            max_candidates=pool_config.max_candidates_per_provider,
            include_provider_router_as_last=pool_config.include_provider_router_as_last_free_fallback,
        )
        logger.info(
            "platform_free_models.provider_discovered",
            provider=provider_slug,
            count=len(provider_records),
        )
        all_records.extend(provider_records)
    return FreePoolSnapshot(catalog, sort_platform_free_records(all_records, max_candidates=0), policies)


def serialize_platform_free_models(records: Sequence[PlatformFreeModelRecord]) -> str:
    models: JsonArray = [
        {
            "provider": record.provider,
            "id": record.id,
            "score": record.score,
            "context_length": record.context_length,
            "max_tokens": record.max_tokens,
            "input_token_limit": record.input_token_limit,
            "supported_parameters": list(record.supported_parameters),
            "input_modalities": list(record.input_modalities),
            "output_modalities": list(record.output_modalities),
            "created": record.created,
            "reasoning_mandatory": record.reasoning_mandatory,
            "free_reason": record.free_reason,
        }
        for record in records
    ]
    return json.dumps(
        {
            "version": PLATFORM_FREE_MODELS_CACHE_VERSION,
            "fetched_at": utcnow_iso(),
            "providers": sorted({record.provider for record in records}),
            "models": models,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def parse_platform_free_models(raw_cache_payload: str | None) -> list[PlatformFreeModelRecord]:
    if raw_cache_payload is None:
        return []
    cache_payload = parse_json_object(raw_cache_payload, "platform.free_models.cache")
    version = cache_payload.get("version")
    if version != PLATFORM_FREE_MODELS_CACHE_VERSION:
        raise ValueError(
            f"platform free-models cache version {version!r} != {PLATFORM_FREE_MODELS_CACHE_VERSION}"
        )
    models_raw = cache_payload.get("models")
    if not isinstance(models_raw, list):
        raise ValueError("platform free-models cache: models must be an array")

    records: list[PlatformFreeModelRecord] = []
    for idx, raw_item in enumerate(models_raw):
        item = require_json_object(raw_item, f"platform.free_models.cache.models[{idx}]")
        provider = _json_str(item.get("provider"))
        model_id = _json_str(item.get("id"))
        if provider is None or model_id is None:
            raise ValueError(
                f"platform.free_models.cache.models[{idx}] requires provider and id"
            )
        # Snapshots can outlive a provider retirement or a change of pool policy.
        expected_reason = _pool_reason(provider)
        if expected_reason is None:
            continue
        score_value = item.get("score")
        if (isinstance(score_value, bool) or not isinstance(score_value, (int, float))
                or score_value < 0 or not math.isfinite(score_value)):
            raise ValueError(f"platform.free_models.cache.models[{idx}].score must be numeric, finite and nonnegative")
        free_reason = _json_str(item.get("free_reason"))
        if free_reason is None:
            raise ValueError(f"platform.free_models.cache.models[{idx}].free_reason is required")
        window = positive_tokens(item.get("context_length"))
        if free_reason != expected_reason or window is None:
            continue
        records.append(
            PlatformFreeModelRecord(
                provider=provider,
                id=model_id,
                score=float(score_value),
                reasoning_mandatory=item.get("reasoning_mandatory") is True,
                context_length=window,
                max_tokens=positive_tokens(item.get("max_tokens")),
                input_token_limit=positive_tokens(item.get("input_token_limit")),
                supported_parameters=tuple(
                    str(parameter)
                    for parameter in require_json_array(
                        item.get("supported_parameters", []),
                        "platform.free_models.supported_parameters",
                    )
                ),
                input_modalities=tuple(
                    str(modality)
                    for modality in require_json_array(
                        item.get("input_modalities", []),
                        "platform.free_models.input_modalities",
                    )
                ),
                output_modalities=tuple(
                    str(modality)
                    for modality in require_json_array(
                        item.get("output_modalities", []),
                        "platform.free_models.output_modalities",
                    )
                ),
                created=_json_int(item.get("created")),
                free_reason=free_reason,
            )
        )
    return records


def free_options_for_capability(
    pins: list[JsonObject], capability: AICapability, *, surface: Literal["company", "node"],
) -> list[JsonObject]:
    """Project verified pins once. Virtual choices never count towards availability."""
    if capability not in FREE_POOL_CAPABILITIES:
        return []
    pins = [pin for pin in pins if positive_tokens(pin.get("context_length")) is not None]
    if capability == AICapability.LLM_VISION:
        pins = [
            pin for pin in pins
            if isinstance(inputs := pin.get("input_modalities"), list) and "image" in inputs
        ]
    if surface == "node" and capability != AICapability.LLM_CHAT:
        return pins
    selector: JsonObject = {"value": LINNEX_LLM_FREE_MODEL, "label": "Free", "kind": "free"}
    if not any(not pin.get("unavailable_reason") for pin in pins):
        selector["unavailable_reason"] = "no_models"
    return [selector, *pins]


def linnex_llms_model_options_from_records(
    records: Iterable[PlatformFreeModelRecord],
) -> list[JsonObject]:
    items: list[JsonObject] = []
    seen: set[str] = set()
    for record in sort_platform_free_records(list(records), max_candidates=0):
        if positive_tokens(record.context_length) is None:
            continue
        value = linnex_llms_model_ref(record.provider, record.id)
        if value in seen:
            continue
        seen.add(value)
        items.append(
            {
                "value": value,
                "label": f"{provider_display_name(record.provider)} / {record.id}",
                "kind": "free_model",
                "provider": record.provider,
                "model_id": record.id,
                "score": record.score,
                "context_length": record.context_length,
                "max_tokens": record.max_tokens,
                "supported_parameters": list(record.supported_parameters),
                "input_modalities": list(record.input_modalities),
                "output_modalities": list(record.output_modalities),
                "free_reason": record.free_reason,
            }
        )
    return items


def _cache_result_payload(
    records: Sequence[PlatformFreeModelRecord],
    *,
    overlay_count: int,
) -> JsonObject:
    return {
        "count": len(records),
        "providers": sorted({record.provider for record in records}),
        "free_policies": {
            provider: platform_free_model_policy_for_provider(provider)
            for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
        },
        "models": [f"{record.provider}:{record.id}" for record in records],
        "overlay_count": overlay_count,
        "redis_ok": True,
    }


type RankingBlock = PriceBlock | Literal[
    "pool_disabled", "model_unavailable", "window_missing", "privacy_blocked",
    "route_not_configured", "route_blocked", "route_no_proxy",
    "spend_unconfirmed", "spend_expired", "spend_changed", "spend_quota_missing",
    "quota_wait", "outside_selection", "awaiting_refresh", "local_unavailable",
]


class FreeModelAccess(BaseModel):
    origin: Literal["local", "zero_price", "account", "manual"]
    context_length: int | None
    restrictions: list[RankingBlock]


@dataclass(frozen=True, slots=True)
class RankedModel:
    catalog: AIModelRecord
    access: FreeModelAccess


@dataclass(frozen=True, slots=True)
class FreeModelRanking:
    models: list[RankedModel]
    providers: dict[str, FreeProviderDiagnostics]
    local: PlatformFreeModelRecord | None


def _connection_blocks(diagnostics: FreeProviderDiagnostics) -> list[RankingBlock]:
    blocks: list[RankingBlock] = []
    match diagnostics.route:
        case "not_configured":
            blocks.append("route_not_configured")
        case "blocked":
            blocks.append("route_blocked")
        case "no_proxy":
            blocks.append("route_no_proxy")
        case "direct" | "direct_then_proxy" | "proxy_then_direct" | "proxy":
            pass
    match diagnostics.spend:
        case "unconfirmed":
            blocks.append("spend_unconfirmed")
        case "changed":
            blocks.append("spend_changed")
        case "expired":
            blocks.append("spend_expired")
        case "quota_missing":
            blocks.append("spend_quota_missing")
        case "confirmed" | "automatic":
            pass
    if diagnostics.quota_wait_seconds:
        blocks.append("quota_wait")
    return blocks


class _SnapshotChanged(RuntimeError):
    """Конкурент уже опубликовал более свежий снимок."""


class PlatformFreeModelsCache:
    """Кэш кандидатов free-pool платформы в Redis процесса."""

    def __init__(self, redis_client: RedisClient, settings: BaseSettings) -> None:
        self._redis: RedisClient = redis_client
        self._settings: BaseSettings = settings

    async def refresh_limits(self) -> None:
        await refresh_free_limits(self._redis, self._settings.llm)

    async def policies(self, llm: LLMConfig) -> dict[str, FreeSpendPolicy]:
        return await free_spend_policies(llm, self._redis)

    async def lock_policy(self, llm: LLMConfig, provider: str, operation_id: str) -> FreeSpendPolicy:
        return await lock_free_spend_policy(llm, provider, redis=self._redis, operation_id=operation_id)

    async def _diagnostics(self, snapshot: FreePoolSnapshot) -> dict[str, FreeProviderDiagnostics]:
        """System-only summary of the actual selection. No network probes or credentials."""
        llm = self._settings.llm
        pool = llm.platform_free_pool
        now = utcnow()
        result: dict[str, FreeProviderDiagnostics] = {}
        proxy = await scoped_proxy(self._settings.proxy)
        routes: dict[str, FreeRoute] = {name: _pool_route(llm, proxy, name) for name in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER}
        waits = await RouterOperation.free_waits({
            name: quota for name, route in routes.items()
            if route != "not_configured" and (quota := snapshot.policies[name].quota) is not None
        })
        for provider, route in routes.items():
            policy = snapshot.policies[provider]
            records = [row for (name, _), row in snapshot.catalog.items() if name == provider]
            result[provider] = FreeProviderDiagnostics(
                version=policy.version, managed=policy.managed, key_count=policy.key_count, spend=policy.spend,
                valid_until=policy.valid_until, quota=policy.quota, quota_required=policy.quota_required,
                quota_managed=policy.quota_managed, route=route, daily_remaining=policy.daily_remaining,
                quota_wait_seconds=max(waits.get(provider, 0), policy.upstream_wait),
                eligible=sum(row.provider == provider for row in snapshot.records) if pool.enabled else 0,
                charge_review=sum(row.free_policy == "charge_review" for row in records),
                expired=sum(_price_block(row, now=now, pool=pool) == "price_expired" for row in records),
                privacy_blocked=sum(
                    _price_block(row, now=now, pool=pool) is None and not _permits_data_use(pool, row.payload)
                    for row in records
                ),
            )
        return result

    async def read_records(
        self, llm: LLMConfig, *, proxy: ProxyConfig | None = None, policies: Mapping[str, FreeSpendPolicy] | None = None,
    ) -> list[PlatformFreeModelRecord]:
        return await self._read_records(llm, policies if policies is not None else await self.policies(llm), proxy=proxy)

    async def _read_records(
        self, llm: LLMConfig, policies: Mapping[str, FreeSpendPolicy], *, proxy: ProxyConfig | None = None,
    ) -> list[PlatformFreeModelRecord]:
        """Apply the consuming process's current policy even to an older Redis snapshot."""
        if not llm.platform_free_pool.enabled:
            return []
        if proxy is None:
            context = get_context()
            company_id = context.active_company.company_id if context and context.active_company else SYSTEM_COMPANY_ID
            proxy = await scoped_proxy(self._settings.proxy, company_id)
        active = {
            provider for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
            if eligible_for_free_pool(llm, proxy, provider, policies[provider])
        }
        local = await local_chat(llm.platform_free_pool)
        if not active:
            return [local.record()] if local else []
        records = parse_platform_free_models(await self._redis.get(PLATFORM_FREE_MODELS_CACHE_KEY))
        candidates = [
            record for record in records if record.provider in active
            and policies[record.provider].permits(record.id)
            and (not record.aggregator or llm.platform_free_pool.include_provider_router_as_last_free_fallback)
        ]
        # A policy change must take effect before the next snapshot refresh,
        # including when a caller pins a specific free model.
        catalog = await AIModelRecord.catalog_entries_by_id_unordered(
            {linnex_llms_model_ref(record.provider, record.id) for record in candidates},
            include_payload=True,
        )
        allowed: list[PlatformFreeModelRecord] = []
        now = utcnow()
        for candidate in candidates:
            entry = catalog.get(linnex_llms_model_ref(candidate.provider, candidate.id))
            if entry is None or _free_reason_for_catalog_record(entry, llm, now=now) is None:
                continue
            limits = ModelTokenLimits.from_catalog(entry.payload, provider=entry.provider, window=entry.context_length)
            allowed.append(replace(
                candidate, context_length=limits.window, input_token_limit=limits.input, max_tokens=limits.output,
            ))
        if local:
            allowed.append(local.record())
        return sort_platform_free_records(allowed, max_candidates=0)

    async def available_records(self, llm: LLMConfig) -> list[PlatformFreeModelRecord]:
        """Skip exhausted accounts during selection. Router reserves atomically at admission."""
        policies = await self.policies(llm)
        records = await self._read_records(llm, policies)
        quotas: dict[str, FreeProviderQuota] = {}
        for provider in {row.provider for row in records}:
            quota = llm.platform_free_pool.quotas.get(provider) if provider == PROVIDER_INFERENCE else policies[provider].quota
            if quota is not None:
                quotas[provider] = quota
        waits = await RouterOperation.free_waits(quotas)
        return [row for row in records if not waits.get(row.provider)
                and (row.provider == PROVIDER_INFERENCE or not policies[row.provider].upstream_wait)]

    async def read_linnex_llms_model_options(self) -> list[JsonObject]:
        return linnex_llms_model_options_from_records(await self.available_records(self._settings.llm))

    async def ranking(self, overlays: Mapping[tuple[str, str], PlatformModelScoreOverlay]) -> FreeModelRanking:
        """Explain discovery without granting access or publishing candidates."""
        llm = self._settings.llm
        pool = llm.platform_free_pool
        snapshot = await fetch_platform_free_pool(self._settings, redis=self._redis, overlays=overlays, include_inactive_catalog=True)
        diagnostics = await self._diagnostics(snapshot)
        selected = {(r.provider, r.id) for r in snapshot.records}
        published = {(r.provider, r.id): r for r in await self._read_records(llm, snapshot.policies)}
        now = utcnow()
        models: list[RankedModel] = []
        for key, record in snapshot.catalog.items():
            account = record.provider in ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS and record.is_free is not False
            chat = _text_chat_record(record)
            candidate = chat and (record.is_free is True or account or record.free_policy == "charge_review")
            if not candidate and key not in overlays:
                continue
            blocks: list[RankingBlock] = []
            window = positive_tokens(record.context_length)
            if not pool.enabled:
                blocks.append("pool_disabled")
            if model_is_blocked(record.availability_status) or not chat:
                blocks.append("model_unavailable")
            if window is None:
                blocks.append("window_missing")
            if price := _price_block(record, now=now, pool=pool):
                blocks.append(price)
            elif diagnostics[record.provider].spend == "automatic" and not diagnostics[record.provider].permits(record.model_id):
                blocks.append("spend_unconfirmed")
            if not _permits_data_use(pool, record.payload):
                blocks.append("privacy_blocked")
            blocks.extend(_connection_blocks(diagnostics[record.provider]))
            if not blocks and (key not in overlays or overlays[key].enabled):
                if key not in selected:
                    blocks.append("outside_selection")
                elif key not in published:
                    blocks.append("awaiting_refresh")
            models.append(RankedModel(record, FreeModelAccess(
                origin="account" if account else "zero_price" if record.is_free is True else "manual",
                context_length=window, restrictions=blocks,
            )))

        local = None
        if pool.local_fallback:
            local = published.get((PROVIDER_INFERENCE, pool.local_fallback))
            local_blocks: list[RankingBlock] = []
            if not pool.enabled:
                local_blocks.append("pool_disabled")
            elif local is None:
                local_blocks.append("local_unavailable")
            elif (quota := pool.quotas.get(PROVIDER_INFERENCE)) and (await RouterOperation.free_waits({PROVIDER_INFERENCE: quota})).get(PROVIDER_INFERENCE):
                local_blocks.append("quota_wait")
            # Use the verified placement's window, even before the next SQL catalog sync.
            profile = AIModelRecord(
                provider=PROVIDER_INFERENCE, model_id=pool.local_fallback, capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",), output_modalities=("text",), supported_parameters=CHAT_PARAMETERS,
                context_length=local.context_length if local else None, is_free=True,
            )
            models.append(RankedModel(profile, FreeModelAccess(
                origin="local", context_length=profile.context_length, restrictions=local_blocks,
            )))
        return FreeModelRanking(models, diagnostics, local)

    async def _write(self, records: Sequence[PlatformFreeModelRecord], *, expected: str | None) -> None:
        # Empty is an authoritative withdrawal. Exceptions during assembly never reach publication.
        published = await self._redis.compare_and_set(
            PLATFORM_FREE_MODELS_CACHE_KEY, expected, serialize_platform_free_models(records),
            ttl=self._settings.llm.platform_free_pool.cache_ttl_seconds,
        )
        if not published:
            raise _SnapshotChanged("Free model snapshot changed during publication")

    async def refresh(self) -> JsonObject:
        settings = self._settings
        expected = await self._redis.get(PLATFORM_FREE_MODELS_CACHE_KEY)
        overlays = platform_model_score_overlays(
            await LLMModelScore.list_unordered_for_capability(AICapability.LLM_CHAT),
        )
        artificial_analysis = await fetch_artificial_analysis_indices(settings)
        snapshot = await fetch_platform_free_pool(
            settings,
            redis=self._redis,
            overlays=overlays,
            artificial_analysis=artificial_analysis,
            persist_artificial_analysis=True,
        )
        overlay_count = len(overlays)
        records = snapshot.records
        await self._write(records, expected=expected)
        logger.info(
            "platform_free_models.cache_refreshed",
            count=len(records),
            providers=sorted({record.provider for record in records}),
            overlay_count=overlay_count,
            ttl_seconds=settings.llm.platform_free_pool.cache_ttl_seconds,
        )
        return _cache_result_payload(records, overlay_count=overlay_count)

    async def rescore(
        self,
        *,
        overlays: Mapping[tuple[str, str], PlatformModelScoreOverlay] | None = None,
    ) -> JsonObject:
        # A concurrent editor can win the publication race. Discard the old
        # calculation and reload BOTH the snapshot version and the SQL overlays.
        retries = 2
        while True:
            expected = await self._redis.get(PLATFORM_FREE_MODELS_CACHE_KEY)
            resolved_overlays = (
                overlays if overlays is not None else platform_model_score_overlays(
                    await LLMModelScore.list_unordered_for_capability(AICapability.LLM_CHAT),
                )
            )
            snapshot = await fetch_platform_free_pool(self._settings, redis=self._redis, overlays=resolved_overlays)
            records = snapshot.records
            try:
                await self._write(records, expected=expected)
            except _SnapshotChanged:
                if overlays is not None or retries == 0:
                    raise
                retries -= 1
            else:
                break
        logger.info(
            "platform_free_models.cache_rescored",
            count=len(records),
            providers=sorted({record.provider for record in records}),
            overlay_count=len(resolved_overlays),
        )
        return _cache_result_payload(records, overlay_count=len(resolved_overlays))


__all__ = [
    "PLATFORM_FREE_MODEL_SOURCE",
    "PLATFORM_FREE_MODELS_CACHE_KEY",
    "PlatformFreeModelRecord",
    "PlatformFreeModelsCache",
    "FreeModelAccess",
    "FreeModelRanking",
    "RankedModel",
    "FreePoolSnapshot",
    "FreeProviderDiagnostics",
    "eligible_for_free_pool",
    "compute_platform_free_record_scores",
    "fetch_artificial_analysis_indices",
    "fetch_platform_free_pool",
    "parse_platform_free_models",
    "platform_free_model_policy_for_provider",
    "platform_free_record_from_model_record",
    "platform_free_records_from_model_records",
    "free_options_for_capability",
    "linnex_llms_model_options_from_records",
    "serialize_platform_free_models",
    "sort_platform_free_records",
    "sort_provider_free_records",
]
