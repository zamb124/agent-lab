"""Команды `frontend/desktop_auth/*`: вход устройства через браузер (PKCE handoff, loopback redirect)."""

from __future__ import annotations

from pydantic import Field

from apps.frontend.di import FrontendDi
from apps.frontend.services.desktop_auth_service import DesktopAuthApproved, DesktopAuthExchanged
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.request_scope import require_company


class DesktopAuthApprovePayload(StrictBaseModel):
    """Подтверждение входа: state и PKCE challenge клиента, его loopback-порт и имя устройства.

    ``callback_port`` — порт, который клиент слушает на ``127.0.0.1`` (RFC 8252);
    ``device_name`` становится именем ключа устройства в консоли компании.
    """

    handoff_state: str = Field(..., min_length=16, max_length=256)
    code_challenge: str = Field(..., pattern=r"^[A-Za-z0-9_-]{43}$")
    device_name: str = Field(..., min_length=1, max_length=120)
    callback_port: int = Field(..., ge=1, le=65535)


class DesktopAuthExchangePayload(StrictBaseModel):
    handoff_code: str = Field(..., min_length=1)
    code_verifier: str = Field(..., pattern=r"^[A-Za-z0-9._~-]{43,128}$")


async def op_desktop_auth_approve(
    payload: DesktopAuthApprovePayload, *, user: User, di: FrontendDi
) -> DesktopAuthApproved:
    """Подтверждение входа сотрудником компании: одноразовый handoff на 60 секунд."""
    _ = user
    scope = require_company()
    return await di.desktop_auth_service.approve(
        company_id=scope.company_id,
        user_id=scope.user_id,
        handoff_state=payload.handoff_state,
        code_challenge=payload.code_challenge,
        device_name=payload.device_name,
        callback_port=payload.callback_port,
    )


async def op_desktop_auth_exchange(
    payload: DesktopAuthExchangePayload, *, user: User | None, di: FrontendDi
) -> DesktopAuthExchanged:
    """Анонимный обмен одноразового кода на ключ устройства."""
    _ = user
    return await di.desktop_auth_service.exchange(
        handoff_code=payload.handoff_code,
        code_verifier=payload.code_verifier,
    )


__all__ = [
    "DesktopAuthApprovePayload",
    "DesktopAuthExchangePayload",
    "op_desktop_auth_approve",
    "op_desktop_auth_exchange",
]
