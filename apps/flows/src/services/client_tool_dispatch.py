"""Client-tool dispatch index: проекция parked ClientToolsInterrupt для подхвата устройствами.

Durable truth — interrupt в ExecutionState ledger. Этот Redis-индекс — ephemeral
routing projection: компаньон пользователя (Linnex Desktop) поллит pending-задачи,
claim'ит их атомарно и исполняет локальные инструменты на своём устройстве, даже
когда сессия ведётся из веб-платформы в браузере.

Инвариант reconcile: канал после каждого run сверяет индекс с финальным state —
interrupt kind=client_tools → mark_pending, любой другой исход → clear_pending.
Записи протухают по TTL и самосливаются при чтении (missing task key → srem).
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Protocol

from pydantic import Field

from core.logging import get_logger
from core.models import StrictBaseModel
from core.types import JsonObject
from core.utils.time import utcnow

logger = get_logger(__name__)

_DEFAULT_TTL_SECONDS = 3 * 24 * 3600  # 72h: задача старше — реалистично мертва, owner-клиент всё ещё может резюмить сам
_CLAIM_TTL_SECONDS = 600  # исполнение волны с approval UX; по истечении claim освобождается сам


class ClientToolDispatchRedisClient(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def set_nx(self, key: str, value: str, ttl_seconds: int) -> bool: ...

    async def setex(self, key: str, seconds: int, value: str) -> bool: ...

    async def delete(self, *keys: str) -> int: ...

    async def sadd(self, key: str, *members: str) -> int: ...

    async def srem(self, key: str, *members: str) -> int: ...

    async def smembers(self, key: str) -> set[str]: ...


class ClientToolPendingCall(StrictBaseModel):
    """Один вызов parked-волны — ровно wire-форма ClientToolCallSpec для компаньона."""

    tool_call_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    arguments: JsonObject = Field(default_factory=dict)
    node_id: str = Field(..., min_length=1)


class ClientToolPendingRecord(StrictBaseModel):
    """Пarked client-tools волна, доступная для подхвата устройством владельца."""

    task_id: str = Field(..., min_length=1)
    context_id: str = Field(..., min_length=1)
    session_id: str = Field(..., min_length=1)
    flow_id: str = Field(..., min_length=1)
    user_id: str = Field(..., min_length=1)
    company_id: str = Field(..., min_length=1)
    question: str = ""
    calls: list[ClientToolPendingCall] = Field(..., min_length=1)
    created_at: str = Field(..., min_length=1)


class ClientToolDispatchStore:
    """Redis-backed index parked client-tools волн + атомарный claim устройствами."""

    def __init__(self, redis_client: ClientToolDispatchRedisClient, ttl_seconds: int = _DEFAULT_TTL_SECONDS):
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._redis: ClientToolDispatchRedisClient = redis_client
        self._ttl_seconds: int = ttl_seconds

    @staticmethod
    def _task_key(task_id: str) -> str:
        return f"client_tools:pending:task:{task_id}"

    @staticmethod
    def _user_key(company_id: str, user_id: str) -> str:
        return f"client_tools:pending:user:{company_id}:{user_id}"

    @staticmethod
    def _claim_key(task_id: str) -> str:
        return f"client_tools:claim:{task_id}"

    async def mark_pending(self, record: ClientToolPendingRecord) -> None:
        """Проецирует parked-волну в индекс (идемпотентно по task_id — перезапись теми же данными)."""
        payload = record.model_dump_json()
        await self._redis.setex(self._task_key(record.task_id), self._ttl_seconds, payload)
        await self._redis.sadd(self._user_key(record.company_id, record.user_id), record.task_id)
        logger.info(
            "flows.client_tools.dispatch.marked",
            task_id=record.task_id,
            user_id=record.user_id,
            calls=len(record.calls),
        )

    async def clear_pending(self, task_id: str) -> None:
        """Снимает задачу с индекса — волна закрыта, отменена или superseded."""
        raw = await self._redis.get(self._task_key(task_id))
        keys = [self._task_key(task_id), self._claim_key(task_id)]
        _ = await self._redis.delete(*keys)
        if raw is not None:
            try:
                record = ClientToolPendingRecord.model_validate_json(raw)
                await self._redis.srem(self._user_key(record.company_id, record.user_id), task_id)
            except (ValueError, TypeError):
                logger.warning("flows.client_tools.dispatch.clear.malformed", task_id=task_id)

    async def get_pending(self, task_id: str) -> ClientToolPendingRecord | None:
        raw = await self._redis.get(self._task_key(task_id))
        if raw is None:
            return None
        try:
            return ClientToolPendingRecord.model_validate_json(raw)
        except (ValueError, TypeError):
            return None

    async def list_pending(self, *, company_id: str, user_id: str) -> list[ClientToolPendingRecord]:
        """Список parked-волн пользователя; протухшие ссылки самосливаются из user-set."""
        user_key = self._user_key(company_id, user_id)
        task_ids = await self._redis.smembers(user_key)
        records: list[ClientToolPendingRecord] = []
        stale: list[str] = []
        for task_id in sorted(task_ids):
            record = await self.get_pending(task_id)
            if record is None:
                stale.append(task_id)
                continue
            records.append(record)
        if stale:
            await self._redis.srem(user_key, *stale)
        records.sort(key=lambda r: r.created_at)
        return records

    async def claim(self, task_id: str, *, device_name: str, ttl_seconds: int = _CLAIM_TTL_SECONDS) -> bool:
        """Атомарный SET NX claim: первое устройство выигрывает, остальные видят occupied."""
        if not device_name.strip():
            raise ValueError("device_name is required")
        return await self._redis.set_nx(self._claim_key(task_id), device_name, ttl_seconds)

    async def claimed_device(self, task_id: str) -> str | None:
        return await self._redis.get(self._claim_key(task_id))

    async def release_claim(self, task_id: str, *, device_name: str) -> bool:
        """Освобождает claim только если он принадлежит этому устройству (retry после локального сбоя)."""
        current = await self._redis.get(self._claim_key(task_id))
        if current is None or current != device_name:
            return False
        _ = await self._redis.delete(self._claim_key(task_id))
        return True

    def expires_at_iso(self) -> str:
        return (utcnow() + timedelta(seconds=self._ttl_seconds)).isoformat()

    @staticmethod
    def now_iso() -> str:
        return utcnow().isoformat()

    @staticmethod
    def encode(record: ClientToolPendingRecord) -> str:
        return record.model_dump_json()

    @staticmethod
    def decode(raw: str) -> ClientToolPendingRecord:
        return ClientToolPendingRecord.model_validate(json.loads(raw))
