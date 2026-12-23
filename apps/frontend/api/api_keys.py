"""REST-зеркало команд `frontend/api_keys/*`."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from apps.frontend.di import Di
from apps.frontend.models import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyListItem,
    ApiKeyRotated,
    ApiKeyUpdate,
    RouterKeyPause,
    RouterKeyRotation,
)
from apps.frontend.realtime.company_operations import (
    ApiKeyIdPayload,
    ApiKeyRenamed,
    ApiKeyRenamePayload,
    ApiKeyRevoked,
    ArchivedRouterKey,
    OffsetPayload,
    RouterActivityPayload,
    RouterKeyHistory,
    RouterKeyHistoryPayload,
    RouterKeyPausePayload,
    RouterKeyRotationPayload,
    op_api_keys_create,
    op_api_keys_list,
    op_api_keys_rename,
    op_api_keys_revoke,
    op_router_key_archive,
    op_router_key_history,
    op_router_key_pause,
    op_router_key_rotate,
    op_router_project_activity,
    op_router_project_limits_list,
    op_router_project_limits_update,
    op_router_project_models_list,
)
from core.ai.router_access import RouterProjectCatalog
from core.billing.router import RouterProjectActivity, RouterProjectBudget, RouterProjectLimits
from core.context import require_context
from core.models.router_key import RouterKeyId, RouterProjectId
from core.pagination import OffsetPage

router = APIRouter(prefix="/api/api-keys", tags=["api-keys"])


@router.get("", response_model=OffsetPage[ApiKeyListItem])
async def list_api_keys(
    di: Di,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[ApiKeyListItem]:
    return await op_api_keys_list(
        OffsetPayload(limit=limit, offset=offset), user=require_context().user, di=di
    )


@router.post("", response_model=ApiKeyCreated)
async def create_api_key(key_data: ApiKeyCreate, di: Di) -> ApiKeyCreated:
    return await op_api_keys_create(key_data, user=require_context().user, di=di)


@router.get("/project-activity", response_model=RouterProjectActivity)
async def project_activity(
    project_id: RouterProjectId, di: Di, key_id: RouterKeyId | None = None,
    operation_id: UUID | None = None, cursor: str | None = None,
) -> RouterProjectActivity:
    """Latest 20 operations or a single X-Request-ID in this company project."""
    return await op_router_project_activity(
        RouterActivityPayload(project_id=project_id, key_id=key_id, operation_id=operation_id, cursor=cursor),
        user=require_context().user, di=di,
    )


@router.get("/project-models", response_model=OffsetPage[RouterProjectCatalog])
async def list_project_models(
    di: Di,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[RouterProjectCatalog]:
    return await op_router_project_models_list(
        OffsetPayload(limit=limit, offset=offset), user=require_context().user, di=di,
    )


@router.get("/project-limits", response_model=OffsetPage[RouterProjectBudget])
async def list_project_limits(
    di: Di,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[RouterProjectBudget]:
    return await op_router_project_limits_list(
        OffsetPayload(limit=limit, offset=offset), user=require_context().user, di=di,
    )


@router.put("/project-limits", response_model=RouterProjectBudget)
async def update_project_limits(body: RouterProjectLimits, di: Di) -> RouterProjectBudget:
    return await op_router_project_limits_update(body, user=require_context().user, di=di)


@router.post("/{key_id}/rotation", response_model=ApiKeyRotated)
async def rotate_router_key(key_id: RouterKeyId, body: RouterKeyRotation, di: Di) -> ApiKeyRotated:
    return await op_router_key_rotate(
        RouterKeyRotationPayload(key_id=key_id, mode=body.mode, revision=body.revision),
        user=require_context().user, di=di,
    )


@router.get("/archive", response_model=OffsetPage[ArchivedRouterKey])
async def archived_router_keys(
    di: Di,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[ArchivedRouterKey]:
    return await op_router_key_archive(
        OffsetPayload(limit=limit, offset=offset), user=require_context().user, di=di,
    )


@router.get("/history", response_model=RouterKeyHistory)
async def router_key_history(
    key_id: RouterKeyId, di: Di, before: Annotated[int | None, Query(ge=1)] = None,
) -> RouterKeyHistory:
    return await op_router_key_history(
        RouterKeyHistoryPayload(key_id=key_id, before=before), user=require_context().user, di=di,
    )


@router.put("/{key_id}/pause", response_model=ApiKeyListItem)
async def pause_router_key(key_id: RouterKeyId, body: RouterKeyPause, di: Di) -> ApiKeyListItem:
    return await op_router_key_pause(
        RouterKeyPausePayload(key_id=key_id, paused=body.paused, revision=body.revision),
        user=require_context().user, di=di,
    )


@router.patch("/{key_id}", response_model=ApiKeyRenamed)
async def update_api_key(key_id: str, body: ApiKeyUpdate, di: Di) -> ApiKeyRenamed:
    return await op_api_keys_rename(
        ApiKeyRenamePayload(key_id=key_id, name=body.name), user=require_context().user, di=di
    )


@router.delete("/{key_id}", response_model=ApiKeyRevoked)
async def revoke_api_key(key_id: str, di: Di) -> ApiKeyRevoked:
    return await op_api_keys_revoke(
        ApiKeyIdPayload(key_id=key_id), user=require_context().user, di=di
    )
