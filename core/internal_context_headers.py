"""Signed platform context headers for trusted service-to-service calls."""

from __future__ import annotations

import hmac
import time
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from core.config import get_settings
from core.models.identity_models import is_platform_user_id

if TYPE_CHECKING:
    from core.models.context_models import Context

HEADER_COMPANY_ID = "X-Platform-Context-Company-Id"
HEADER_USER_ID = "X-Platform-Context-User-Id"
HEADER_ISSUED_AT = "X-Platform-Context-Iat"
HEADER_SIGNATURE = "X-Platform-Context-Signature"
HEADER_INITIATOR_USER_ID = "X-Platform-Context-Initiator-Id"
HEADER_SESSION_ID = "X-Platform-Context-Session-Id"

_TTL_SECONDS = 300


@dataclass(frozen=True, slots=True)
class InternalContextHeaders:
    company_id: str
    user_id: str
    issued_at: int
    initiator_user_id: str | None = None
    session_id: str | None = None


def _secret() -> str:
    auth = get_settings().auth
    secret = auth.jwt_secret_key or auth.secret_key
    if secret is None or not secret.strip():
        raise ValueError("auth.jwt_secret_key or auth.secret_key is required for internal context headers")
    return secret


def _message(
    company_id: str,
    user_id: str,
    issued_at: int,
    initiator_user_id: str | None = None,
    session_id: str | None = None,
) -> bytes:
    """Каноническая форма подписываемого сообщения.

    v1 (``iat.company.user``) — когда ни initiator, ни session не распространяются:
    байтовая совместимость со старым форматом, rolling deploy не ломает валидацию.
    v2 (``iat.company.user.initiator.session``) — фиксированные позиции, пустая строка =
    отсутствие измерения; оба поля подписаны, подделка initiator/session невозможна.
    """
    base = f"{issued_at}.{company_id}.{user_id}"
    if initiator_user_id is None and session_id is None:
        return base.encode("utf-8")
    return f"{base}.{initiator_user_id or ''}.{session_id or ''}".encode("utf-8")


def _signature(
    company_id: str,
    user_id: str,
    issued_at: int,
    initiator_user_id: str | None = None,
    session_id: str | None = None,
) -> str:
    return hmac.new(
        _secret().encode("utf-8"),
        _message(company_id, user_id, issued_at, initiator_user_id, session_id),
        sha256,
    ).hexdigest()


def build_internal_context_headers(
    *,
    company_id: str,
    user_id: str,
    initiator_user_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, str]:
    cid = company_id.strip()
    uid = user_id.strip()
    if not cid:
        raise ValueError("company_id is required for internal context headers")
    if not uid:
        raise ValueError("user_id is required for internal context headers")
    initiator = initiator_user_id.strip() if initiator_user_id is not None else ""
    session = session_id.strip() if session_id is not None else ""
    issued_at = int(time.time())
    headers = {
        HEADER_COMPANY_ID: cid,
        HEADER_USER_ID: uid,
        HEADER_ISSUED_AT: str(issued_at),
        HEADER_SIGNATURE: _signature(
            cid, uid, issued_at, initiator or None, session or None
        ),
    }
    if initiator:
        headers[HEADER_INITIATOR_USER_ID] = initiator
    if session:
        headers[HEADER_SESSION_ID] = session
    return headers


def signed_context_headers(context: Context | None) -> dict[str, str]:
    """Передать в доверенный сервис только идентичность из реестра платформы."""
    if context is None or context.active_company is None or not is_platform_user_id(context.user.user_id):
        return {}
    initiator = context.metadata.get("initiator_user_id")
    return build_internal_context_headers(
        company_id=context.active_company.company_id,
        user_id=context.user.user_id,
        initiator_user_id=initiator if isinstance(initiator, str) else None,
        session_id=context.session_id or None,
    )


def parse_internal_context_headers(headers: Mapping[str, str]) -> InternalContextHeaders | None:
    company_id = (headers.get(HEADER_COMPANY_ID) or "").strip()
    user_id = (headers.get(HEADER_USER_ID) or "").strip()
    issued_at_raw = (headers.get(HEADER_ISSUED_AT) or "").strip()
    signature = (headers.get(HEADER_SIGNATURE) or "").strip()
    present_count = sum(1 for value in (company_id, user_id, issued_at_raw, signature) if value)
    if present_count == 0:
        return None
    if present_count != 4:
        raise ValueError("Incomplete internal context headers")
    try:
        issued_at = int(issued_at_raw)
    except ValueError as exc:
        raise ValueError("Invalid internal context header timestamp") from exc
    now = int(time.time())
    if issued_at < now - _TTL_SECONDS or issued_at > now + 30:
        raise ValueError("Expired internal context headers")
    initiator_user_id = (headers.get(HEADER_INITIATOR_USER_ID) or "").strip() or None
    session_id = (headers.get(HEADER_SESSION_ID) or "").strip() or None
    expected = _signature(company_id, user_id, issued_at, initiator_user_id, session_id)
    if not hmac.compare_digest(signature, expected):
        raise ValueError("Invalid internal context header signature")
    return InternalContextHeaders(
        company_id=company_id,
        user_id=user_id,
        issued_at=issued_at,
        initiator_user_id=initiator_user_id,
        session_id=session_id,
    )
