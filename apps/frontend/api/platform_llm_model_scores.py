"""REST-зеркало команд `frontend/llm_model_scores/*` (только компания system)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter

from apps.frontend.di import Di
from apps.frontend.realtime.llm_model_scores_operations import (
    LLMModelScoreDeletePayload,
    LLMModelScoreDeleteResponse,
    LLMModelScoreListResponse,
    LLMModelScoreMutationResponse,
    LLMModelScoreUpsertRequest,
    op_llm_model_scores_decide_spend,
    op_llm_model_scores_delete,
    op_llm_model_scores_list,
    op_llm_model_scores_probe_providers,
    op_llm_model_scores_refresh_cache,
    op_llm_model_scores_upsert,
)
from core.ai.free_spend import FreeSpendDecision
from core.ai.providers import AICapability
from core.context import require_context
from core.types import JsonObject
from core.websocket import EmptyPayload

router = APIRouter(
    prefix="/api/platform/llm-model-scores",
    tags=["frontend", "platform", "llm-model-scores"],
)


@router.get("", response_model=LLMModelScoreListResponse)
async def list_llm_model_scores(di: Di) -> LLMModelScoreListResponse:
    return await op_llm_model_scores_list(EmptyPayload(), user=require_context().user, di=di)


@router.put("", response_model=LLMModelScoreMutationResponse)
async def upsert_llm_model_score(
    payload: LLMModelScoreUpsertRequest, di: Di
) -> LLMModelScoreMutationResponse:
    return await op_llm_model_scores_upsert(payload, user=require_context().user, di=di)


@router.delete("/{capability}/{provider}/{model_id:path}", response_model=LLMModelScoreDeleteResponse)
async def delete_llm_model_score(
    capability: Literal[AICapability.LLM_CHAT], provider: str, model_id: str, di: Di
) -> LLMModelScoreDeleteResponse:
    return await op_llm_model_scores_delete(
        LLMModelScoreDeletePayload(capability=capability, provider=provider, model_id=model_id),
        user=require_context().user,
        di=di,
    )


@router.put("/spend")
async def decide_llm_provider_spend(payload: FreeSpendDecision, di: Di) -> JsonObject:
    return await op_llm_model_scores_decide_spend(payload, user=require_context().user, di=di)


@router.post("/refresh-cache")
async def refresh_llm_model_scores_cache(di: Di) -> JsonObject:
    return await op_llm_model_scores_refresh_cache(
        EmptyPayload(), user=require_context().user, di=di
    )


@router.post("/probe-providers", response_model=LLMModelScoreListResponse)
async def probe_llm_model_score_providers(di: Di) -> LLMModelScoreListResponse:
    return await op_llm_model_scores_probe_providers(
        EmptyPayload(), user=require_context().user, di=di
    )
