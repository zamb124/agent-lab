"""PKCE-handoff входа устройства через браузер: одноразовый 60-секундный код в Redis GETDEL.

Клиент устройства генерирует ``code_verifier``/``code_challenge`` (S256), слушает loopback-порт
и открывает ``/desktop-auth``; сотрудник подтверждает вход — ``DesktopAuthService.approve``
кладёт handoff в Redis и отдаёт redirect на ``http://127.0.0.1:{callback_port}/auth/callback``
(RFC 8252). Клиент сверяет ``state`` и меняет ``{handoff_code, code_verifier}`` через
``DesktopAuthService.exchange`` на ``ApiKeyRecord`` (``hum_...``) с именем устройства.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import urlencode

from pydantic import Field

from core.clients.redis_client import RedisClient
from core.errors.boundary import PlatformAccessDeniedError
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.api_key import ApiKeyRecord
from core.models.identity_models import Company, User

logger = get_logger(__name__)

DESKTOP_AUTH_HANDOFF_TTL_SECONDS = 60
DESKTOP_AUTH_KEY_SCOPES: tuple[str, ...] = ("agents:read", "agents:write")

_HANDOFF_KEY_PREFIX = "desktop_auth_handoff:"


def pkce_challenge_s256(code_verifier: str) -> str:
    """base64url без паддинга от sha256 верификатора — канон RFC 7636."""
    if not code_verifier:
        raise ValueError("code_verifier must be non-empty")
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(*, code_verifier: str, code_challenge: str) -> bool:
    if not code_challenge:
        raise ValueError("code_challenge must be non-empty")
    return secrets.compare_digest(pkce_challenge_s256(code_verifier), code_challenge)


class DesktopAuthHandoff(StrictBaseModel):
    """Подтверждённый вход до обмена: кто подтвердил и чем клиент докажет, что он тот же."""

    company_id: str
    user_id: str
    code_challenge: str
    device_name: str
    handoff_state: str


class DesktopAuthApproved(StrictBaseModel):
    handoff_code: str = Field(..., min_length=1)
    redirect_url: str = Field(..., min_length=1)
    expires_in_seconds: int = Field(..., ge=1)


class DesktopAuthExchanged(StrictBaseModel):
    """Секрет ``api_key`` возвращается один раз; в БД остаётся только sha256.

    ``user_name`` и ``company_subdomain`` — значения ``User.name`` и ``Company.subdomain``
    как есть: имя пользователя бывает пустым, поддомена у компании может не быть.
    """

    api_key: str = Field(..., min_length=1)
    company_id: str = Field(..., min_length=1)
    company_name: str = Field(..., min_length=1)
    company_subdomain: str | None
    user_id: str = Field(..., min_length=1)
    user_name: str


def _handoff_key(handoff_code: str) -> str:
    if not handoff_code:
        raise ValueError("handoff_code must be non-empty")
    return f"{_HANDOFF_KEY_PREFIX}{handoff_code}"


class DesktopAuthHandoffStore:
    """Handoff подтверждённого входа в Redis: запись на TTL кода, забор атомарным GETDEL."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def store(self, handoff_code: str, handoff: DesktopAuthHandoff) -> None:
        _ = await self._redis.setex(
            _handoff_key(handoff_code), DESKTOP_AUTH_HANDOFF_TTL_SECONDS, handoff.model_dump_json()
        )

    async def consume(self, handoff_code: str) -> DesktopAuthHandoff | None:
        """Код одноразовый даже при параллельном обмене; истёкший или чужой код — None."""
        handoff_json = await self._redis.getdel(_handoff_key(handoff_code))
        if handoff_json is None:
            return None
        return DesktopAuthHandoff.model_validate_json(handoff_json)


class DesktopAuthService:
    """Вход устройства: подтверждение сотрудником в браузере и обмен кода на ключ устройства."""

    def __init__(self, handoff_store: DesktopAuthHandoffStore) -> None:
        self._handoff_store: DesktopAuthHandoffStore = handoff_store

    async def approve(
        self,
        *,
        company_id: str,
        user_id: str,
        handoff_state: str,
        code_challenge: str,
        device_name: str,
        callback_port: int,
    ) -> DesktopAuthApproved:
        handoff_code = secrets.token_urlsafe(32)
        await self._handoff_store.store(
            handoff_code,
            DesktopAuthHandoff(
                company_id=company_id,
                user_id=user_id,
                code_challenge=code_challenge,
                device_name=device_name,
                handoff_state=handoff_state,
            ),
        )
        # Хост redirect всегда loopback: клиент слушает порт на своей машине (RFC 8252),
        # поэтому сервер не принимает от клиента произвольный адрес возврата.
        query = urlencode({"code": handoff_code, "state": handoff_state})
        logger.info(
            "desktop_auth.approved",
            company_id=company_id,
            user_id=user_id,
            device_name=device_name,
        )
        return DesktopAuthApproved(
            handoff_code=handoff_code,
            redirect_url=f"http://127.0.0.1:{callback_port}/auth/callback?{query}",
            expires_in_seconds=DESKTOP_AUTH_HANDOFF_TTL_SECONDS,
        )

    async def exchange(self, *, handoff_code: str, code_verifier: str) -> DesktopAuthExchanged:
        handoff = await self._handoff_store.consume(handoff_code)
        if handoff is None:
            raise PlatformAccessDeniedError("handoff code is invalid or expired")
        if not verify_pkce_s256(code_verifier=code_verifier, code_challenge=handoff.code_challenge):
            raise PlatformAccessDeniedError("PKCE verification failed")
        company = await Company.get(handoff.company_id)
        if company is None:
            raise PlatformAccessDeniedError("company not found")
        user = await User.get(handoff.user_id)
        if user is None:
            raise PlatformAccessDeniedError("user not found")
        secret = f"hum_{secrets.token_urlsafe(32)}"
        record = ApiKeyRecord(
            key_id=f"key_{secrets.token_urlsafe(16)}",
            company_id=company.company_id,
            name=handoff.device_name,
            key_hash=hashlib.sha256(secret.encode()).hexdigest(),
            key_prefix=secret[:12],
            scopes=list(DESKTOP_AUTH_KEY_SCOPES),
            created_by=user.user_id,
        )
        _ = await ApiKeyRecord.set(record)
        logger.info(
            "desktop_auth.exchanged",
            company_id=company.company_id,
            user_id=user.user_id,
            key_id=record.key_id,
        )
        return DesktopAuthExchanged(
            api_key=secret,
            company_id=company.company_id,
            company_name=company.name,
            company_subdomain=company.subdomain,
            user_id=user.user_id,
            user_name=user.name,
        )


__all__ = [
    "DESKTOP_AUTH_HANDOFF_TTL_SECONDS",
    "DESKTOP_AUTH_KEY_SCOPES",
    "DesktopAuthApproved",
    "DesktopAuthExchanged",
    "DesktopAuthHandoff",
    "DesktopAuthHandoffStore",
    "DesktopAuthService",
    "pkce_challenge_s256",
    "verify_pkce_s256",
]
