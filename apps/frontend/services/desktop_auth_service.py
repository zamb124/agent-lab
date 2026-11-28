"""PKCE-handoff авторизации Linnex Desktop: одноразовый 60-секундный код в Redis GETDEL.

Flow: десктоп генерирует ``code_verifier``/``code_challenge`` (S256) и открывает браузер
на ``/desktop-auth``; пользователь подтверждает подключение → ``op_desktop_auth_approve``
пишет handoff в Redis и возвращает одноразовый ``handoff_code`` для deep-link
``linnex://auth/callback``; десктоп обменивает ``{handoff_code, code_verifier}`` через
``op_desktop_auth_exchange`` на именованный ``ApiKeyRecord`` (``hum_...``) устройства.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timezone

from core.clients.redis_client import RedisClient
from core.models.api_key import ApiKeyRecord
from core.types import JsonObject, parse_json_object

DESKTOP_AUTH_HANDOFF_TTL_SECONDS = 60
DESKTOP_AUTH_KEY_SCOPES: tuple[str, ...] = ("agents:read", "agents:write")

_DESKTOP_AUTH_HANDOFF_PREFIX = "desktop_auth_handoff:"


def desktop_auth_handoff_redis_key(handoff_code: str) -> str:
    code = handoff_code.strip()
    if not code:
        raise ValueError("handoff_code must be non-empty")
    return f"{_DESKTOP_AUTH_HANDOFF_PREFIX}{code}"


def new_handoff_code() -> str:
    return secrets.token_urlsafe(32)


def pkce_challenge_s256(code_verifier: str) -> str:
    """base64url-no-pad sha256 верификатора — канон RFC 7636."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(*, code_verifier: str, code_challenge: str) -> bool:
    if not code_verifier or not code_challenge:
        return False
    return secrets.compare_digest(pkce_challenge_s256(code_verifier), code_challenge)


async def store_desktop_auth_handoff(
    *,
    redis: RedisClient,
    handoff_code: str,
    payload: JsonObject,
    ttl_seconds: int = DESKTOP_AUTH_HANDOFF_TTL_SECONDS,
) -> None:
    if ttl_seconds < 1:
        raise ValueError("ttl_seconds must be positive")
    raw = json.dumps(payload, ensure_ascii=False)
    ok = await redis.setex(desktop_auth_handoff_redis_key(handoff_code), ttl_seconds, raw)
    if not ok:
        raise RuntimeError("desktop_auth_handoff: redis SETEX failed")


async def consume_desktop_auth_handoff(
    *,
    redis: RedisClient,
    handoff_code: str,
) -> JsonObject | None:
    """Атомарный GETDEL: код одноразовый даже при параллельном обмене."""
    raw = await redis.getdel(desktop_auth_handoff_redis_key(handoff_code))
    if raw is None or raw == "":
        return None
    return parse_json_object(raw, "desktop_auth_handoff payload")


async def create_desktop_api_key(
    *,
    company_id: str,
    user_id: str,
    device_name: str,
) -> tuple[ApiKeyRecord, str]:
    """Именованный ключ устройства: секрет показывается один раз, в БД — только sha256."""
    secret = f"hum_{secrets.token_urlsafe(32)}"
    key_id = f"key_{secrets.token_urlsafe(16)}"
    record = ApiKeyRecord(
        key_id=key_id,
        company_id=company_id,
        name=f"Linnex Desktop ({device_name})" if device_name else "Linnex Desktop",
        key_hash=hashlib.sha256(secret.encode()).hexdigest(),
        key_prefix=secret[:12],
        scopes=list(DESKTOP_AUTH_KEY_SCOPES),
        created_by=user_id,
        revoked=False,
        created_at=datetime.now(timezone.utc),
    )
    _ = await ApiKeyRecord.set(record)
    return record, secret


__all__ = [
    "DESKTOP_AUTH_HANDOFF_TTL_SECONDS",
    "DESKTOP_AUTH_KEY_SCOPES",
    "consume_desktop_auth_handoff",
    "create_desktop_api_key",
    "desktop_auth_handoff_redis_key",
    "new_handoff_code",
    "pkce_challenge_s256",
    "store_desktop_auth_handoff",
    "verify_pkce_s256",
]
