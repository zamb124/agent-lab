"""Client-tools dispatch ops: pending-индекс и claim устройствами владельца.

Компаньон (Linnex Desktop) поллит pending-задачи пользователя, атомарно claim'ит
и исполняет local-инструменты на своём устройстве — даже когда сессия ведётся
из веб-платформы. Результаты уходят обычным A2A client_tool_results путём;
fail-closed валидация на границе канала отвергает чужие/устаревшие результаты.
"""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.realtime.operations import require_company_member
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimPayload,
    ClientToolClaimResponse,
    ClientToolPendingItem,
    ClientToolPendingResponse,
    ClientToolReleasePayload,
    ClientToolReleaseResponse,
)
from core.models.identity_models import User
from core.websocket import EmptyPayload, raise_not_found


async def op_flows_client_tools_pending(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ClientToolPendingResponse:
    """Pending client-tools волны ТОЛЬКО текущего пользователя в активной компании."""
    _ = payload
    company = await require_company_member(di)
    store = di.client_tool_dispatch_store
    records = await store.list_pending(company_id=company.company_id, user_id=user.user_id)
    items: list[ClientToolPendingItem] = []
    for record in records:
        claimed_by = await store.claimed_device(record.task_id)
        items.append(ClientToolPendingItem(record=record, claimed_by=claimed_by))
    return ClientToolPendingResponse(items=items)


async def op_flows_client_tools_claim(
    payload: ClientToolClaimPayload,
    *,
    user: User,
    di: Di,
) -> ClientToolClaimResponse:
    """Атомарный claim волны устройством: первый wins, чужие задачи — not_found."""
    company = await require_company_member(di)
    store = di.client_tool_dispatch_store
    record = await store.get_pending(payload.task_id)
    if record is None or record.user_id != user.user_id or record.company_id != company.company_id:
        raise_not_found(LookupError("Client tools task not found"))
    granted = await store.claim(payload.task_id, device_name=payload.device_name)
    claimed_by = await store.claimed_device(payload.task_id)
    return ClientToolClaimResponse(granted=granted, claimed_by=claimed_by)


async def op_flows_client_tools_release(
    payload: ClientToolReleasePayload,
    *,
    user: User,
    di: Di,
) -> ClientToolReleaseResponse:
    """Освобождение claim после локального сбоя устройства — волна доступна для retry."""
    company = await require_company_member(di)
    store = di.client_tool_dispatch_store
    record = await store.get_pending(payload.task_id)
    if record is None or record.user_id != user.user_id or record.company_id != company.company_id:
        raise_not_found(LookupError("Client tools task not found"))
    released = await store.release_claim(payload.task_id, device_name=payload.device_name)
    return ClientToolReleaseResponse(released=released)
