"""REST mirror of the console commands for local model placements."""

from fastapi import APIRouter

from apps.frontend.di import Di
from apps.frontend.realtime.inference_operations import (
    LocalModelCancelPayload,
    LocalModelCreateRequest,
    LocalModelDeleteResponse,
    LocalModelIdPayload,
    LocalModelItem,
    LocalModelListResponse,
    op_local_model_cancel,
    op_local_model_create,
    op_local_model_list,
    op_local_model_remove,
    op_local_model_retry,
)
from core.context import require_context
from core.websocket import EmptyPayload

router = APIRouter(prefix="/api/ai-router", tags=["inference-models"])


@router.get("/models", response_model=LocalModelListResponse)
async def list_registry_models(di: Di) -> LocalModelListResponse:
    return await op_local_model_list(
        EmptyPayload(), user=require_context().user, di=di
    )


@router.post("/models", response_model=LocalModelItem)
async def add_registry_model(
    payload: LocalModelCreateRequest,
    di: Di,
) -> LocalModelItem:
    return await op_local_model_create(
        payload, user=require_context().user, di=di
    )


@router.post("/models/{model_id}/retry", response_model=LocalModelItem)
async def retry_download(model_id: str, di: Di) -> LocalModelItem:
    return await op_local_model_retry(
        LocalModelIdPayload(model_id=model_id), user=require_context().user, di=di
    )


@router.delete("/models/{model_id}", response_model=LocalModelDeleteResponse)
async def delete_registry_model(
    model_id: str,
    di: Di,
) -> LocalModelDeleteResponse:
    return await op_local_model_remove(
        LocalModelIdPayload(model_id=model_id), user=require_context().user, di=di
    )


@router.post("/models/{model_id}/replacements/{candidate_id}/cancel", response_model=LocalModelItem)
async def cancel_replacement(model_id: str, candidate_id: str, di: Di) -> LocalModelItem:
    return await op_local_model_cancel(
        LocalModelCancelPayload(model_id=model_id, candidate_id=candidate_id), user=require_context().user, di=di,
    )
