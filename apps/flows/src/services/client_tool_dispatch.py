"""Client-tool dispatch index: проекция parked ClientToolsInterrupt для подхвата устройствами.

Durable truth — interrupt в ExecutionState ledger. Этот Redis-индекс — ephemeral
routing projection: приложение Linnex Agent пользователя поллит pending-волны без
устройства-исполнителя (сессии веб-платформы в браузере), claim'ит их атомарно и
исполняет локальные инструменты на своей машине. Волну сессии, чей клиент сам
исполняет инструменты, помечает ``device_name`` — её подхватывает только этот клиент.

Инвариант reconcile: канал после каждого run сверяет индекс с финальным state —
interrupt kind=client_tools → mark_pending, любой другой исход → clear_pending.
Записи протухают по TTL и самосливаются при чтении (missing task key → srem).
"""

from __future__ import annotations

from typing import Protocol

from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolPendingItem,
    ClientToolPendingRecord,
    ClientToolRefreshResponse,
    ClientToolReleaseResponse,
)
from core.errors.boundary import PlatformNotFoundError
from core.logging import get_logger
from core.pagination import ListResponse
from core.types import JsonValue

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

    async def eval(self, script: str, numkeys: int, *keys_and_args: JsonValue) -> JsonValue: ...


# Атомарный refresh claim: продлевает TTL только если claim всё ещё принадлежит
# устройству. Протухший или перехваченный claim refresh не воскрешает — владелец
# узнаёт о потере по False и обязан остановить исполнение волны.
_REFRESH_CLAIM_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then"
    " return redis.call('setex', KEYS[1], ARGV[2], ARGV[1])"
    " else return 0 end"
)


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
        _ = await self._redis.setex(self._task_key(record.task_id), self._ttl_seconds, payload)
        _ = await self._redis.sadd(self._user_key(record.company_id, record.user_id), record.task_id)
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
            record = ClientToolPendingRecord.model_validate_json(raw)
            _ = await self._redis.srem(self._user_key(record.company_id, record.user_id), task_id)

    async def get_pending(self, task_id: str) -> ClientToolPendingRecord | None:
        raw = await self._redis.get(self._task_key(task_id))
        if raw is None:
            return None
        return ClientToolPendingRecord.model_validate_json(raw)

    async def list_pending_by_created_at_asc(
        self, *, company_id: str, user_id: str
    ) -> list[ClientToolPendingRecord]:
        """Parked-волны пользователя в порядке парковки; протухшие ссылки самосливаются из user-set."""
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
            _ = await self._redis.srem(user_key, *stale)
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

    async def refresh_claim(self, task_id: str, *, device_name: str, ttl_seconds: int = _CLAIM_TTL_SECONDS) -> bool:
        """Атомарно продлевает claim владельца; False — claim потерян (протух или перехвачен)."""
        if not device_name.strip():
            raise ValueError("device_name is required")
        result = await self._redis.eval(
            _REFRESH_CLAIM_LUA, 1, self._claim_key(task_id), device_name, str(ttl_seconds)
        )
        return result == "OK"


class ClientToolDispatchService:
    """Pending-волны пользователя, claim и release устройством владельца."""

    def __init__(self, store: ClientToolDispatchStore) -> None:
        self._store: ClientToolDispatchStore = store

    async def list_pending(self, *, company_id: str, user_id: str) -> ListResponse[ClientToolPendingItem]:
        """Parked-волны только этого пользователя в компании, с текущим claim каждой."""
        records = await self._store.list_pending_by_created_at_asc(company_id=company_id, user_id=user_id)
        items = [
            ClientToolPendingItem(
                record=record,
                claimed_by=await self._store.claimed_device(record.task_id),
            )
            for record in records
        ]
        return ListResponse[ClientToolPendingItem](items=items)

    async def claim(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
        device_name: str,
    ) -> ClientToolClaimResponse:
        """Атомарный claim: первое устройство выигрывает; волну клиента сессии берёт только он сам."""
        record = await self._require_owned(company_id=company_id, user_id=user_id, task_id=task_id)
        if record.device_name is not None and record.device_name != device_name:
            return ClientToolClaimResponse(
                granted=False,
                claimed_by=await self._store.claimed_device(task_id),
            )
        granted = await self._store.claim(task_id, device_name=device_name)
        return ClientToolClaimResponse(
            granted=granted,
            claimed_by=await self._store.claimed_device(task_id),
        )

    async def release(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
        device_name: str,
    ) -> ClientToolReleaseResponse:
        """Освобождение claim после локального сбоя устройства — волна снова доступна для claim.
        Исполнитель зовёт release только при незавершённом drain: завершённая волна уходит
        из индекса вместе с результатами, и протухший claim собирает TTL."""
        _ = await self._require_owned(company_id=company_id, user_id=user_id, task_id=task_id)
        released = await self._store.release_claim(task_id, device_name=device_name)
        return ClientToolReleaseResponse(released=released)

    async def refresh(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
        device_name: str,
    ) -> ClientToolRefreshResponse:
        """Heartbeat владельца claim: продлевает TTL, пока устройство активно исполняет волну.

        False — claim потерян (протух или перехвачен): исполнение обязано остановиться
        без коммита результатов, волну подхватит другой проход после grace-окна.
        """
        _ = await self._require_owned(company_id=company_id, user_id=user_id, task_id=task_id)
        refreshed = await self._store.refresh_claim(task_id, device_name=device_name)
        return ClientToolRefreshResponse(refreshed=refreshed)

    async def _require_owned(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
    ) -> ClientToolPendingRecord:
        # Чужая волна неотличима от отсутствующей: существование задачи другого
        # пользователя не раскрывается.
        record = await self._store.get_pending(task_id)
        if record is None or record.user_id != user_id or record.company_id != company_id:
            raise PlatformNotFoundError("Client tools task not found")
        return record
