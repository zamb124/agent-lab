"""Снимок PlatformEvent по event_id."""

from __future__ import annotations

from fastapi import APIRouter

from apps.realtime.di import Di
from apps.realtime.services.notifications import delivery_audience
from core.context import get_context
from core.events.contract import PlatformEvent
from core.models.context_models import Context
from core.websocket import WsCommandError

router = APIRouter()


@router.get("/events/{event_id}/terminal", response_model=PlatformEvent)
async def get_terminal_platform_event(event_id: str, di: Di) -> PlatformEvent:
    context = get_context()
    if context is None:
        raise RuntimeError("get_terminal_platform_event requires request context")
    try:
        terminal = await di.bus_service.get_terminal_for_causation(event_id)
    except KeyError:
        raise WsCommandError("not_found", f"terminal for {event_id} not found", error_code="not_found") from None
    await _require_readable_snapshot(
        terminal, di,
        user_id=context.user.user_id,
        company_id=_require_active_company_id(context),
        not_found_detail=f"terminal for {event_id} not found",
    )
    return terminal


@router.get("/events/{event_id}", response_model=PlatformEvent)
async def get_platform_event(event_id: str, di: Di) -> PlatformEvent:
    context = get_context()
    if context is None:
        raise RuntimeError("get_platform_event requires request context")
    try:
        event = await di.bus_service.get_event(event_id)
    except KeyError:
        raise WsCommandError("not_found", f"event {event_id} not found", error_code="not_found") from None
    await _require_readable_snapshot(
        event, di,
        user_id=context.user.user_id,
        company_id=_require_active_company_id(context),
        not_found_detail=f"event {event_id} not found",
    )
    return event


def _require_active_company_id(context: Context) -> str:
    if context.active_company is None:
        raise WsCommandError("forbidden", "active company is required", error_code="forbidden")
    return context.active_company.company_id


async def _require_readable_snapshot(
    event: PlatformEvent,
    di: Di,
    *,
    user_id: str,
    company_id: str,
    not_found_detail: str,
) -> None:
    if not _user_may_read_event(event, user_id=user_id):
        raise WsCommandError("not_found", not_found_detail, error_code="not_found")
    if event.delivery and event.delivery.requirements:
        if user_id not in (await delivery_audience(event, di.authz_service) or set()):
            raise WsCommandError("not_found", not_found_detail, error_code="not_found")
    if event.company_id != company_id and event.company_id != "system":
        raise WsCommandError("not_found", not_found_detail, error_code="not_found")


def _user_may_read_event(event: PlatformEvent, *, user_id: str) -> bool:
    if event.meta.actor_user_id == user_id:
        return True
    if event.delivery is None:
        return False
    if event.delivery.user_ids is not None and user_id in event.delivery.user_ids:
        return True
    if event.delivery.company_id is not None:
        return True
    if event.delivery.broadcast:
        return True
    return False
