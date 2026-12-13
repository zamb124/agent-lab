"""Client-tools dispatch ops: pending-индекс и claim устройствами владельца.

Приложение Linnex Agent поллит pending-волны пользователя, атомарно claim'ит
и исполняет local-инструменты на своей машине — даже когда сессия ведётся
из веб-платформы. Результаты уходят обычным A2A client_tool_results путём;
fail-closed валидация на границе канала отвергает чужие/устаревшие результаты.
"""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolHeartbeatPayload,
    ClientToolHeartbeatResponse,
    ClientToolLeasePayload,
    ClientToolPendingItem,
    ClientToolPendingPayload,
    ClientToolRefreshResponse,
    ClientToolReleaseResponse,
)
from apps.flows.src.services.client_tool_wave_events import build_wave_phase_event
from core.models.identity_models import User
from core.pagination import ListResponse
from core.request_scope import require_company_viewer


async def op_flows_client_tools_pending(
    payload: ClientToolPendingPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[ClientToolPendingItem]:
    _ = user
    scope = await require_company_viewer(di.authz_service)
    # Просмотр очереди из интерфейса не регистрирует исполнителя.
    if payload.device_name is not None:
        await di.client_tool_dispatch_service.presence.heartbeat(
            company_id=scope.company_id,
            user_id=scope.user_id,
            device_name=payload.device_name,
        )
    return await di.client_tool_dispatch_service.list_pending(
        company_id=scope.company_id,
        user_id=scope.user_id,
    )


async def op_flows_client_tools_claim(
    payload: ClientToolLeasePayload,
    *,
    user: User,
    di: Di,
) -> ClientToolClaimResponse:
    _ = user
    scope = await require_company_viewer(di.authz_service)
    response = await di.client_tool_dispatch_service.claim(
        company_id=scope.company_id,
        user_id=scope.user_id,
        task_id=payload.task_id,
        device_name=payload.device_name,
        lease_id=payload.lease_id,
    )
    if response.granted:
        # Live-статус волны (I7): устройство подхватило исполнение — durable outbox-событие,
        # браузер видит смену фазы в tail SubscribeToTask и перерисовывает баннер.
        task, sequence = await A2ATaskProjection.require_any_task_with_sequence(
            company_id=scope.company_id,
            task_id=payload.task_id,
        )
        _ = await di.a2a_task_projection_service.publish(
            company_id=scope.company_id,
            event=build_wave_phase_event(
                task,
                phase="executing",
                device_name=payload.device_name,
                source_sequence=sequence,
            ),
        )
    return response


async def op_flows_client_tools_release(
    payload: ClientToolLeasePayload,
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
        lease_id=payload.lease_id,
    )


async def op_flows_client_tools_refresh(
    payload: ClientToolLeasePayload,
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
        lease_id=payload.lease_id,
    )


async def op_flows_client_tools_heartbeat(
    payload: ClientToolHeartbeatPayload,
    *,
    user: User,
    di: Di,
) -> ClientToolHeartbeatResponse:
    """Presence-heartbeat устройства: fail-fast парковки и observability читают live-список."""
    _ = user
    scope = await require_company_viewer(di.authz_service)
    await di.client_tool_dispatch_service.presence.heartbeat(
        company_id=scope.company_id,
        user_id=scope.user_id,
        device_name=payload.device_name,
    )
    return ClientToolHeartbeatResponse(ok=True)
