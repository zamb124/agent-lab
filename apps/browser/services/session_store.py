"""
Хранилище снимков состояния сессии (cookies, storage_state, sessionStorage) в Redis.

Состояние сессии переживает рестарт пода и доступно между процессами: оно лежит в
Redis с TTL по ключу `browser:session_state:v2:<owner>:<state_key>`. Это позволяет warm/restore
сценариям (повторное открытие контекста с теми же cookies/storage) работать durable,
а не теряться вместе с памятью процесса.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import asdict
from hashlib import sha256
from urllib.parse import urlparse

from pydantic import TypeAdapter, ValidationError

from apps.browser.models.types import (
    BrowserContextHandle,
    BrowserPage,
    BrowserStorageState,
    ContextSignature,
    SessionStateBlob,
)
from apps.browser.services.page_evaluate import evaluate_json_value
from core.clients.redis_client import RedisClient, RedisOperationError
from core.context import get_context
from core.context.scope import current_active_company_id
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object

_STORAGE_STATE_ADAPTER: TypeAdapter[BrowserStorageState] = TypeAdapter(BrowserStorageState)

_KEY_PREFIX = "browser:session_state:v2:"


def browser_owner_id() -> str:
    """Derive the browser namespace solely from the server execution context."""
    context = get_context()
    user_id = context.user.user_id if context is not None else None
    scope = json.dumps([current_active_company_id(), user_id])
    return sha256(scope.encode()).hexdigest()


class SessionStateStore:
    """
    Redis-хранилище `SessionStateBlob` по ключу.

    Связи:
    - Используется interactor-ом при сохранении и восстановлении контекста.
    - Сериализует/десериализует `SessionStateBlob` в JSON.

    Инварианты:
    - Доступ к отсутствующему ключу приводит к `KeyError`.
    - Неуспешная запись в Redis приводит к `RedisOperationError` (без тихой потери состояния).
    - `capture_from` сохраняет state в формате, пригодном для `ContextFactory.create_context`.
    """

    def __init__(self, *, redis_client: RedisClient, ttl_sec: int) -> None:
        if ttl_sec <= 0:
            raise ValueError("ttl_sec must be positive")
        self._redis: RedisClient = redis_client
        self._ttl_sec: int = ttl_sec

    @staticmethod
    def _generate_key() -> str:
        return secrets.token_hex(16)

    @staticmethod
    def _redis_key(state_key: str) -> str:
        if not state_key:
            raise ValueError("state_key is required")
        return f"{_KEY_PREFIX}{browser_owner_id()}:{state_key}"

    @staticmethod
    def _serialize(blob: SessionStateBlob) -> str:
        return json.dumps(asdict(blob), ensure_ascii=False)

    @staticmethod
    def _deserialize(raw: str) -> SessionStateBlob:
        data = parse_json_object(raw, "session state")
        return SessionStateBlob(
            shared_storage_key=_require_str(data, "shared_storage_key"),
            storage_state=_storage_state(data["storage_state"]),
            session_storage_by_origin=_session_storage_by_origin(data["session_storage_by_origin"]),
            current_url=_require_str(data, "current_url"),
            context_signature_hash=_require_str(data, "context_signature_hash"),
        )

    async def put(self, blob: SessionStateBlob) -> str:
        key = self._generate_key()
        ok = await self._redis.set(self._redis_key(key), self._serialize(blob), ttl=self._ttl_sec)
        if not ok:
            raise RedisOperationError("Redis is unavailable, session state was not saved")
        return key

    async def get(self, state_key: str) -> SessionStateBlob:
        raw = await self._redis.get(self._redis_key(state_key))
        if raw is None:
            raise KeyError("Unknown state_key")
        return self._deserialize(raw)

    async def delete(self, state_key: str) -> None:
        _ = await self._redis.delete(self._redis_key(state_key))

    async def capture_from(
        self,
        context: BrowserContextHandle,
        page: BrowserPage,
        *,
        shared_storage_key: str,
        context_signature: ContextSignature,
    ) -> str:
        current_url = page.url
        if current_url.startswith("about:"):
            raise ValueError("Cannot save state: current_url must be a real URL, not about:*")
        origin = origin_from_url(current_url)
        storage_state = await context.storage_state()
        dumped = require_json_object(
            await evaluate_json_value(
                page,
                """() => {
                const out = {};
                for (let i = 0; i < sessionStorage.length; i++) {
                    const k = sessionStorage.key(i);
                    if (k !== null) {
                        const v = sessionStorage.getItem(k);
                        if (v !== null) out[k] = v;
                    }
                }
                return out;
            }""",
                "sessionStorage",
            ),
            "sessionStorage",
        )
        session_storage_dump: dict[str, str] = {}
        for key, value in dumped.items():
            if not isinstance(value, str):
                raise ValueError("sessionStorage dump must contain only string -> string")
            session_storage_dump[key] = value
        by_origin: dict[str, dict[str, str]] = {origin: dict(session_storage_dump)}
        blob = SessionStateBlob(
            shared_storage_key=shared_storage_key,
            storage_state=storage_state,
            session_storage_by_origin=by_origin,
            current_url=current_url,
            context_signature_hash=context_signature.stable_hash(),
        )
        return await self.put(blob)


def _require_str(data: JsonObject, field_name: str) -> str:
    value = data[field_name]
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    return value


def _storage_state(value: JsonValue) -> BrowserStorageState:
    try:
        return _STORAGE_STATE_ADAPTER.validate_python(value)
    except ValidationError as exc:
        raise ValueError("storage_state must be a Playwright storage state") from exc


def _session_storage_by_origin(value: JsonValue) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict):
        raise ValueError("session_storage_by_origin must be a JSON object")
    by_origin: dict[str, dict[str, str]] = {}
    for origin, entries in value.items():
        if not isinstance(entries, dict):
            raise ValueError("session_storage_by_origin values must be JSON objects")
        bucket: dict[str, str] = {}
        for key, item in entries.items():
            if not isinstance(item, str):
                raise ValueError("sessionStorage values must be strings")
            bucket[key] = item
        by_origin[origin] = bucket
    return by_origin


def origin_from_url(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid URL for origin: {url}")
    return f"{parsed.scheme}://{parsed.netloc}"
