"""Client-tools dispatch ops: pending-индекс и claim устройствами владельца.

Приложение Linnex Agent поллит pending-волны пользователя, атомарно claim'ит
и исполняет local-инструменты на своей машине — даже когда сессия ведётся
из веб-платформы. Результаты уходят обычным A2A client_tool_results путём;
fail-closed валидация на границе канала отвергает чужие/устаревшие результаты.
"""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimPayload,
    ClientToolClaimResponse,
    ClientToolPendingItem,
    ClientToolRefreshResponse,
    ClientToolReleasePayload,
    ClientToolReleaseResponse,
)
from core.models.identity_models import User
from core.pagination import ListResponse
from core.request_scope import require_company_viewer
from core.websocket import EmptyPayload


async def op_flows_client_tools_pending(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[ClientToolPendingItem]:
    _ = payload, user
    scope = await require_company_viewer(di.authz_service)
    return await di.client_tool_dispatch_service.list_pending(
        company_id=scope.company_id,
        user_id=scope.user_id,
    )


async def op_flows_client_tools_claim(
    payload: ClientToolClaimPayload,
    *,
    user: User,
    di: Di,
) -> ClientToolClaimResponse:
    _ = user
    scope = await require_company_viewer(di.authz_service)
    return await di.client_tool_dispatch_service.claim(
        company_id=scope.company_id,
        user_id=scope.user_id,
        task_id=payload.task_id,
        device_name=payload.device_name,
    )


async def op_flows_client_tools_release(
    payload: ClientToolReleasePayload,
    *,
    user: User,
    di: Di,
) -> ClientToolReleaseResponse:
    _ = user
    scope = await require_company_viewer(di.authz_service)
    return await di.client_tool_dispatch_service.release(
        company_id=scope.company_id,
        user_id=scope.user_id,
        task_id=payload.task_id,
        device_name=payload.device_name,
    )


async def op_flows_client_tools_refresh(
    payload: ClientToolReleasePayload,
    *,
    user: User,
    di: Di,
) -> ClientToolRefreshResponse:
    _ = user
    scope = await require_company_viewer(di.authz_service)
    return await di.client_tool_dispatch_service.refresh(
        company_id=scope.company_id,
        user_id=scope.user_id,
        task_id=payload.task_id,
        device_name=payload.device_name,
    )
