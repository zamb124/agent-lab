"""REST-зеркало команд `frontend/desktop_auth/*` (вход устройства через браузер)."""

from fastapi import APIRouter

from apps.frontend.di import Di
from apps.frontend.realtime.desktop_auth_operations import (
    DesktopAuthApprovePayload,
    DesktopAuthExchangePayload,
    op_desktop_auth_approve,
    op_desktop_auth_exchange,
)
from apps.frontend.services.desktop_auth_service import DesktopAuthApproved, DesktopAuthExchanged
from core.context import get_context, require_context

router = APIRouter(prefix="/api/desktop-auth", tags=["desktop-auth"])


@router.post("/approve", response_model=DesktopAuthApproved)
async def approve_desktop_auth(body: DesktopAuthApprovePayload, di: Di) -> DesktopAuthApproved:
    return await op_desktop_auth_approve(body, user=require_context().user, di=di)


@router.post("/exchange", response_model=DesktopAuthExchanged)
async def exchange_desktop_auth(body: DesktopAuthExchangePayload, di: Di) -> DesktopAuthExchanged:
    # Pre-session команда: клиент обменивает одноразовый код до появления любой сессии.
    context = get_context()
    return await op_desktop_auth_exchange(body, user=context.user if context else None, di=di)
