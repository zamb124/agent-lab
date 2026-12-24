"""Команды скоринга платформенных LLM (только компания system): overlay-оценки free pool, кеш, probe провайдеров."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from apps.frontend.di import Di
from core.ai.free_pool import FreeProviderDiagnostics, PlatformFreeModelsCache
from core.ai.models import EDITORIAL_PRIOR_CAP, AIModelRecord, LLMModelScore
from core.ai.providers import AICapability
from core.ai.scoring import (
    PlatformModelScoreOverlay,
    compute_platform_model_score,
    platform_model_score_overlays,
)
from core.clients.llm.provider_runtime_status import (
    LLMModelRuntimeStatus,
    LLMProviderRuntimeStatus,
    LLMRuntimeStatusService,
)
from core.context import require_context
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.request_scope import require_system_admin
from core.types import JsonObject
from core.utils.time import Instant
from core.websocket import EmptyPayload, raise_invalid

logger = get_logger(__name__)


class LLMModelScoreItem(LLMModelRuntimeStatus):
    capability: Literal[AICapability.LLM_CHAT]
    score: float
    enabled: bool
    editorial_prior: float = 0.0
    note: str | None = None
    has_overlay_row: bool = False
    intelligence_index: float | None = None
    coding_index: float | None = None
    agentic_index: float | None = None
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    updated_by_user_id: str | None = None
    created_at: Instant | None = None
    updated_at: Instant | None = None


@dataclass(frozen=True)
class _ScoreCatalogRow:
    catalog_record: AIModelRecord
    overlay: PlatformModelScoreOverlay | None
    overlay_row: LLMModelScore | None


class LLMModelScoreListResponse(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    items: list[LLMModelScoreItem]
    providers: list[LLMProviderRuntimeStatus]


class LLMModelScoreUpsertRequest(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    model_id: str = Field(min_length=1, max_length=512)
    capability: Literal[AICapability.LLM_CHAT]
    enabled: bool = True
    editorial_prior: float = Field(
        default=0.0,
        ge=-EDITORIAL_PRIOR_CAP,
        le=EDITORIAL_PRIOR_CAP,
    )
    note: str | None = None


class LLMModelScoreMutationResponse(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    item: LLMModelScoreItem
    cache_rescore: JsonObject


class LLMModelScoreDeleteResponse(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    deleted: bool
    cache_rescore: JsonObject


class LLMModelScoreDeletePayload(StrictBaseModel):
    capability: Literal[AICapability.LLM_CHAT]
    provider: str = Field(min_length=1)
    model_id: str = Field(min_length=1)


def _item_from_catalog(
    catalog_record: AIModelRecord,
    *,
    overlay: PlatformModelScoreOverlay | None,
    overlay_row: LLMModelScore | None,
    runtime: LLMModelRuntimeStatus,
) -> LLMModelScoreItem:
    computed = compute_platform_model_score(
        catalog_record,
        AICapability.LLM_CHAT,
        overlay=overlay,
    )
    aa = catalog_record.artificial_analysis
    enabled = overlay.enabled if overlay is not None else True
    return LLMModelScoreItem(
        provider=runtime.provider,
        model_id=runtime.model_id,
        availability=runtime.availability,
        cooldown_seconds=runtime.cooldown_seconds,
        error_class=runtime.error_class,
        error_text=runtime.error_text,
        http_status=runtime.http_status,
        chat_health=runtime.chat_health,
        chat_samples=runtime.chat_samples,
        chat_failures=runtime.chat_failures,
        chat_p90_ms=runtime.chat_p90_ms,
        capability=AICapability.LLM_CHAT,
        score=computed.score,
        enabled=enabled,
        editorial_prior=overlay.editorial_prior if overlay is not None else 0.0,
        note=overlay.note if overlay is not None else None,
        has_overlay_row=overlay_row is not None,
        intelligence_index=aa.intelligence_index if aa is not None else None,
        coding_index=aa.coding_index if aa is not None else None,
        agentic_index=aa.agentic_index if aa is not None else None,
        score_breakdown=computed.breakdown,
        updated_by_user_id=overlay_row.updated_by_user_id if overlay_row is not None else None,
        created_at=overlay_row.created_at if overlay_row is not None else None,
        updated_at=overlay_row.updated_at if overlay_row is not None else None,
    )


async def _build_score_catalog_rows(
    cache: PlatformFreeModelsCache,
) -> tuple[list[_ScoreCatalogRow], dict[str, FreeProviderDiagnostics]]:
    capability = AICapability.LLM_CHAT
    score_rows = await LLMModelScore.list_unordered_for_capability(capability)
    overlays = platform_model_score_overlays(score_rows)
    db_rows = {(row.provider, row.model_id): row for row in score_rows}
    snapshot = await cache.scored_catalog(overlays)
    seen: set[tuple[str, str]] = set()
    rows: list[_ScoreCatalogRow] = []

    for pool_record in snapshot.records:
        key = (pool_record.provider, pool_record.id)
        seen.add(key)
        catalog_record = snapshot.catalog.get(key)
        if catalog_record is None:
            raise ValueError(f"free-pool record {pool_record.provider}:{pool_record.id} is missing from the catalog")
        rows.append(
            _ScoreCatalogRow(
                catalog_record=catalog_record,
                overlay=overlays.get(key),
                overlay_row=db_rows.get(key),
            )
        )

    for key, row in sorted(db_rows.items()):
        if key in seen:
            continue
        catalog_record = snapshot.catalog.get(key)
        if catalog_record is None:
            continue
        rows.append(
            _ScoreCatalogRow(
                catalog_record=catalog_record,
                overlay=overlays.get(key),
                overlay_row=row,
            )
        )
    return rows, await cache.diagnostics(snapshot)


def _overlay_enabled(overlay: PlatformModelScoreOverlay | None) -> bool:
    if overlay is None:
        return True
    return overlay.enabled


async def _score_list_response(
    status_service: LLMRuntimeStatusService, cache: PlatformFreeModelsCache,
) -> LLMModelScoreListResponse:
    rows, diagnostics = await _build_score_catalog_rows(cache)
    status_by_key, providers = await status_service.collect_free_pool_runtime_status(
        [
            (
                row.catalog_record.provider,
                row.catalog_record.model_id,
                _overlay_enabled(row.overlay),
            )
            for row in rows
        ],
    )
    items: list[LLMModelScoreItem] = []
    for row in rows:
        status = status_by_key.get((row.catalog_record.provider, row.catalog_record.model_id))
        if status is None:
            raise ValueError(
                f"runtime status is missing for {row.catalog_record.provider}:{row.catalog_record.model_id}"
            )
        items.append(
            _item_from_catalog(
                row.catalog_record,
                overlay=row.overlay,
                overlay_row=row.overlay_row,
                runtime=status,
            )
        )
    for provider in providers:
        provider.diagnostics = diagnostics[provider.provider]
    return LLMModelScoreListResponse(items=items, providers=providers)


async def op_llm_model_scores_list(
    payload: EmptyPayload, *, user: User, di: Di
) -> LLMModelScoreListResponse:
    _ = payload, user
    _ = await require_system_admin(di.authz_service)
    return await _score_list_response(
        di.llm_runtime_status_service,
        di.platform_free_models_cache,
    )


async def op_llm_model_scores_upsert(
    payload: LLMModelScoreUpsertRequest, *, user: User, di: Di
) -> LLMModelScoreMutationResponse:
    _ = await require_system_admin(di.authz_service)
    catalog_record = await AIModelRecord.by_provider_and_model_id(
        payload.provider, payload.model_id
    )
    if catalog_record is None:
        raise_invalid(ValueError("model not found in catalog"))
    if payload.capability not in catalog_record.capabilities:
        raise_invalid(ValueError("model does not support chat"))
    result = await LLMModelScore.upsert_result_by_provider_model_id_and_capability(
        provider=payload.provider,
        model_id=payload.model_id,
        capability=payload.capability,
        enabled=payload.enabled,
        editorial_prior=payload.editorial_prior,
        note=payload.note,
        updated_by_user_id=user.user_id,
    )
    cache_rescore = await di.platform_free_models_cache.rescore()
    overlay = PlatformModelScoreOverlay(
        enabled=bool(result.row.enabled),
        editorial_prior=float(result.row.editorial_prior),
        note=result.row.note,
    )
    status_by_key, _providers = await di.llm_runtime_status_service.collect_free_pool_runtime_status(
        [(payload.provider, payload.model_id, payload.enabled)],
    )
    runtime = status_by_key.get((payload.provider, payload.model_id))
    if runtime is None:
        raise ValueError(f"runtime status is missing for {payload.provider}:{payload.model_id}")
    item = _item_from_catalog(catalog_record, overlay=overlay, overlay_row=result.row, runtime=runtime)
    logger.info(
        "frontend.llm_model_score_upserted",
        provider=result.row.provider,
        model_id=result.row.model_id,
        score=item.score,
        actor_user_id=user.user_id,
    )
    return LLMModelScoreMutationResponse(item=item, cache_rescore=cache_rescore)


async def op_llm_model_scores_delete(
    payload: LLMModelScoreDeletePayload, *, user: User, di: Di
) -> LLMModelScoreDeleteResponse:
    _ = await require_system_admin(di.authz_service)
    deleted = await LLMModelScore.delete_by_provider_model_id_and_capability(
        provider=payload.provider, model_id=payload.model_id, capability=payload.capability
    )
    cache_rescore = await di.platform_free_models_cache.rescore()
    logger.info(
        "frontend.llm_model_score_deleted",
        provider=payload.provider,
        model_id=payload.model_id,
        capability=AICapability(payload.capability).value,
        deleted=deleted,
        actor_user_id=user.user_id,
    )
    return LLMModelScoreDeleteResponse(deleted=deleted, cache_rescore=cache_rescore)


async def op_llm_model_scores_refresh_cache(
    payload: EmptyPayload, *, user: User, di: Di
) -> JsonObject:
    _ = payload
    _ = await require_system_admin(di.authz_service)
    result = await di.platform_free_models_cache.refresh()
    logger.info(
        "frontend.llm_model_score_cache_refreshed",
        actor_user_id=user.user_id,
        count=result.get("count"),
        providers=result.get("providers"),
    )
    return result


async def op_llm_model_scores_probe_providers(
    payload: EmptyPayload, *, user: User, di: Di
) -> LLMModelScoreListResponse:
    _ = payload
    admin = await require_system_admin(di.authz_service)
    snapshots = await di.llm_runtime_status_service.probe_providers(
        company_id=admin.company_id, user_id=admin.user_id, namespace=require_context().active_namespace,
        request_id=str(uuid4()),
    )
    logger.info("frontend.llm_model_score_providers_probed", actor_user_id=user.user_id, count=len(snapshots))
    return await _score_list_response(
        di.llm_runtime_status_service,
        di.platform_free_models_cache,
    )
