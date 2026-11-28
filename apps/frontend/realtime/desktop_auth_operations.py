"""Команды `frontend/desktop_auth/*`: 1-click вход Linnex Desktop через браузер (PKCE handoff)."""

from __future__ import annotations

from pydantic import Field

from apps.frontend.di import FrontendDi
from apps.frontend.services.desktop_auth_service import (
    DESKTOP_AUTH_HANDOFF_TTL_SECONDS,
    consume_desktop_auth_handoff,
    create_desktop_api_key,
    new_handoff_code,
    store_desktop_auth_handoff,
    verify_pkce_s256,
)
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import Company, User
from core.request_scope import require_company
from core.types import require_json_object
from core.websocket import raise_forbidden

logger = get_logger(__name__)

DESKTOP_AUTH_CALLBACK_SCHEME = "linnex"


class DesktopAuthApprovePayload(StrictBaseModel):
    """Параметры подтверждения от десктопа: state, PKCE challenge и имя устройства.

    ``callback_port`` — loopback-порт terminal-клиента (headless CLI без deep-link
    регистрации): redirect идёт на ``http://127.0.0.1:{port}`` вместо ``linnex://``.
    """

    handoff_state: str = Field(..., min_length=16, max_length=256)
    code_challenge: str = Field(..., min_length=43, max_length=43)
    device_name: str = Field(default="", max_length=120)
    callback_port: int | None = Field(default=None, ge=1, le=65535)


class DesktopAuthApproved(StrictBaseModel):
    handoff_code: str = Field(..., min_length=1)
    redirect_url: str = Field(..., min_length=1)
    expires_in_seconds: int = Field(..., ge=1)


class DesktopAuthExchangePayload(StrictBaseModel):
    handoff_code: str = Field(..., min_length=1)
    code_verifier: str = Field(..., min_length=43, max_length=128)


class DesktopAuthExchanged(StrictBaseModel):
    """Секрет ``api_key`` возвращается один раз; в БД остаётся только sha256."""

    api_key: str = Field(..., min_length=1)
    company_id: str = Field(..., min_length=1)
    company_name: str = Field(..., min_length=1)
    company_subdomain: str = Field(..., min_length=1)
    user_id: str = Field(..., min_length=1)
    user_name: str = Field(..., min_length=1)


async def op_desktop_auth_approve(
    payload: DesktopAuthApprovePayload, *, user: User, di: FrontendDi
) -> DesktopAuthApproved:
    """Подтверждение входа сотрудником компании: одноразовый handoff в Redis на 60 секунд."""
    scope = require_company()
    handoff_code = new_handoff_code()
    await store_desktop_auth_handoff(
        redis=di.redis_client,
        handoff_code=handoff_code,
        payload=require_json_object(
            {
                "company_id": scope.company_id,
                "user_id": user.user_id,
                "code_challenge": payload.code_challenge,
                "device_name": payload.device_name.strip(),
                "handoff_state": payload.handoff_state,
            },
            "desktop_auth.approve_payload",
        ),
    )
    if payload.callback_port is not None:
        # Terminal login: headless CLI слушает loopback, deep-link ему недоступен.
        redirect_url = (
            f"http://127.0.0.1:{payload.callback_port}/auth/callback"
            f"?code={handoff_code}&state={payload.handoff_state}"
        )
    else:
        redirect_url = (
            f"{DESKTOP_AUTH_CALLBACK_SCHEME}://auth/callback"
            f"?code={handoff_code}&state={payload.handoff_state}"
        )
    logger.info(
        "desktop_auth.approved",
        company_id=scope.company_id,
        user_id=user.user_id,
        device_name=payload.device_name.strip(),
    )
    return DesktopAuthApproved(
        handoff_code=handoff_code,
        redirect_url=redirect_url,
        expires_in_seconds=DESKTOP_AUTH_HANDOFF_TTL_SECONDS,
    )


async def op_desktop_auth_exchange(
    payload: DesktopAuthExchangePayload, *, user: User | None, di: FrontendDi
) -> DesktopAuthExchanged:
    """Анонимный обмен одноразового кода на ключ устройства: GETDEL + проверка PKCE S256."""
    _ = user
    handoff = await consume_desktop_auth_handoff(
        redis=di.redis_client,
        handoff_code=payload.handoff_code,
    )
    if handoff is None:
        raise_forbidden(ValueError("handoff code is invalid or expired"))
    expected_challenge = handoff.get("code_challenge")
    if not isinstance(expected_challenge, str) or not verify_pkce_s256(
        code_verifier=payload.code_verifier,
        code_challenge=expected_challenge,
    ):
        raise_forbidden(ValueError("PKCE verification failed"))
    company_id = handoff.get("company_id")
    user_id = handoff.get("user_id")
    device_name = handoff.get("device_name")
    if not isinstance(company_id, str) or not company_id:
        raise_forbidden(ValueError("handoff payload has no company_id"))
    if not isinstance(user_id, str) or not user_id:
        raise_forbidden(ValueError("handoff payload has no user_id"))
    if not isinstance(device_name, str):
        device_name = ""

    company = await Company.get(company_id)
    if company is None:
        raise_forbidden(ValueError("company not found"))
    key_user = await User.get(user_id)
    if key_user is None:
        raise_forbidden(ValueError("user not found"))

    record, secret = await create_desktop_api_key(
        company_id=company_id,
        user_id=user_id,
        device_name=device_name,
    )
    user_name = (key_user.name or "").strip() or user_id
    company_subdomain = (company.subdomain or "").strip()
    logger.info(
        "desktop_auth.exchanged",
        company_id=company_id,
        user_id=user_id,
        key_id=record.key_id,
    )
    return DesktopAuthExchanged(
        api_key=secret,
        company_id=company_id,
        company_name=company.name,
        company_subdomain=company_subdomain,
        user_id=user_id,
        user_name=user_name,
    )


__all__ = [
    "DesktopAuthApprovePayload",
    "DesktopAuthApproved",
    "DesktopAuthExchangePayload",
    "DesktopAuthExchanged",
    "op_desktop_auth_approve",
    "op_desktop_auth_exchange",
]
