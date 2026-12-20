"""Client-tools dispatch поверх durable-таблицы client_tool_waves + presence устройств.

Дurable-состояние волны — строка ``ClientToolWave`` (пишется в транзакции RunTerminal,
I5). Redis хранит только ephemeral presence: heartbeat устройства при poll/heartbeat,
по которому fail-fast решает, есть ли живой исполнитель. Claim — lease-UPDATE в таблице,
атомарный и переживающий потерю Redis.
"""

from __future__ import annotations

from typing import Protocol

from apps.flows.src.models.chat_project_session import ChatProjectSession
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolPendingItem,
    ClientToolPendingRecord,
    ClientToolRefreshResponse,
    ClientToolReleaseResponse,
)
from apps.flows.src.models.client_tool_wave import ClientToolWave, ClientToolWaveStatus
from core.errors.boundary import PlatformNotFoundError
from core.logging import get_logger
from core.pagination import ListResponse
from core.utils.time import format_instant, utcnow

logger = get_logger(__name__)

# TTL presence-heartbeat устройства: Desktop поллит каждые 5 с, мёртвое устройство
# исчезает из live-списка через 30 с после последнего сигнала.
PRESENCE_TTL_SECONDS = 30


class ClientToolDispatchRedisClient(Protocol):
    """Минимальный Redis-контракт presence устройств."""

    async def setex(self, key: str, seconds: int, value: str) -> bool: ...
    async def scan_keys(self, match: str, *, count: int = 500) -> list[str]: ...


class ClientToolPresenceStore:
    """Ephemeral presence устройств пользователя: heartbeat в Redis-hash, TTL записи — TTL ключа."""

    def __init__(self, redis_client: ClientToolDispatchRedisClient) -> None:
        self._redis: ClientToolDispatchRedisClient = redis_client

    @staticmethod
    def _prefix(company_id: str, user_id: str) -> str:
        return f"client_tools:presence:{company_id}:{user_id}:"

    async def heartbeat(
        self,
        *,
        company_id: str,
        user_id: str,
        device_name: str,
        ttl_seconds: int = PRESENCE_TTL_SECONDS,
    ) -> None:
        """Отметить устройство живым на ttl_seconds — ключ с TTL, протухание само собой. Пустые аргументы — ValueError."""
        if company_id.strip() == "":
            raise ValueError("company_id is required")
        if user_id.strip() == "":
            raise ValueError("user_id is required")
        if device_name.strip() == "":
            raise ValueError("device_name is required")
        _ = await self._redis.setex(self._prefix(company_id, user_id) + device_name, ttl_seconds, "1")

    async def live_devices(self, *, company_id: str, user_id: str) -> list[str]:
        """Имена устройств с непротухшим heartbeat."""
        prefix = self._prefix(company_id, user_id)
        keys = await self._redis.scan_keys(prefix + "*")
        return sorted(key[len(prefix):] for key in keys if key.startswith(prefix))


def record_from_wave(wave: ClientToolWave) -> ClientToolPendingRecord:
    """Wire-запись pending-волны из строки таблицы; wire-контракт Desktop не меняется."""
    return ClientToolPendingRecord(
        task_id=wave.task_id,
        context_id=wave.context_id,
        session_id=wave.session_id,
        flow_id=wave.flow_id,
        user_id=wave.user_id,
        company_id=wave.company_id,
        question=wave.question,
        calls=wave.call_specs(),
        device_name=wave.device_name,
        created_at=format_instant(wave.parked_at),
    )


class ClientToolDispatchService:
    """Pending-волны пользователя, claim/release/refresh lease и presence устройств."""

    def __init__(self, presence_store: ClientToolPresenceStore) -> None:
        self._presence: ClientToolPresenceStore = presence_store

    @property
    def presence(self) -> ClientToolPresenceStore:
        """Presence-store для heartbeat endpoint'ов и fail-fast."""
        return self._presence

    async def list_pending(self, *, company_id: str, user_id: str) -> ListResponse[ClientToolPendingItem]:
        """Pending-волны только этого пользователя в компании, с текущим claim каждой."""
        waves = await ClientToolWave.list_pending_for_user_by_parked_at_asc(
            company_id=company_id,
            user_id=user_id,
        )
        now = utcnow()
        items = [
            ClientToolPendingItem(
                record=record_from_wave(wave),
                claimed_by=wave.active_claim_owner(now),
            )
            for wave in waves
        ]
        return ListResponse[ClientToolPendingItem](items=items)

    async def claim(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
        device_name: str,
        lease_id: str,
    ) -> ClientToolClaimResponse:
        """Атомарный lease-claim: первое устройство выигрывает; self-bound волну берёт только она."""
        wave = await self._require_owned(company_id=company_id, user_id=user_id, task_id=task_id)
        if wave.status == ClientToolWaveStatus.closed:
            return ClientToolClaimResponse(granted=False, claimed_by=None)
        project_id = await ChatProjectSession.project_for_session(company_id, user_id, wave.session_id)
        granted_wave = await ClientToolWave.claim(
            task_id=wave.task_id,
            device_name=device_name,
            lease_id=lease_id,
            now=utcnow(),
        )
        claimed_by = granted_wave.claimed_by if granted_wave is not None else wave.claimed_by
        granted = granted_wave is not None and granted_wave.claimed_by == device_name
        if granted:
            logger.info(
                "flows.client_tools.claimed",
                task_id=task_id,
                device=device_name,
            )
        return ClientToolClaimResponse(
            granted=granted, claimed_by=claimed_by, project_id=project_id if granted else None,
        )

    async def release(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
        device_name: str,
        lease_id: str,
    ) -> ClientToolReleaseResponse:
        """Освобождение claim после локального сбоя устройства — волна снова доступна для claim."""
        wave = await self._require_owned(company_id=company_id, user_id=user_id, task_id=task_id)
        released = await ClientToolWave.release_claim(
            task_id=wave.task_id,
            device_name=device_name,
            lease_id=lease_id,
            now=utcnow(),
        )
        return ClientToolReleaseResponse(released=released)

    async def refresh(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
        device_name: str,
        lease_id: str,
    ) -> ClientToolRefreshResponse:
        """Keep-alive владельца claim: lease продлевается, пока устройство исполняет волну.

        False — claim потерян (протух или перехвачен): исполнение обязано остановиться
        без коммита результатов, волну добьёт sweeper дедлайна или другой проход.
        """
        wave = await self._require_owned(company_id=company_id, user_id=user_id, task_id=task_id)
        refreshed = await ClientToolWave.refresh_claim(
            task_id=wave.task_id,
            device_name=device_name,
            lease_id=lease_id,
            now=utcnow(),
        )
        return ClientToolRefreshResponse(refreshed=refreshed)

    async def live_devices(self, *, company_id: str, user_id: str) -> list[str]:
        """Живые устройства пользователя по presence-heartbeat (для fail-fast и observability)."""
        return await self._presence.live_devices(company_id=company_id, user_id=user_id)

    async def _require_owned(
        self,
        *,
        company_id: str,
        user_id: str,
        task_id: str,
    ) -> ClientToolWave:
        # Чужая волна неотличима от отсутствующей: существование задачи другого
        # пользователя не раскрывается.
        wave = await ClientToolWave.by_task_id(task_id)
        if (
            wave is None
            or wave.user_id != user_id
            or wave.company_id != company_id
        ):
            raise PlatformNotFoundError("Client tools task not found")
        return wave


__all__ = [
    "PRESENCE_TTL_SECONDS",
    "ClientToolDispatchRedisClient",
    "ClientToolDispatchService",
    "ClientToolPresenceStore",
    "record_from_wave",
]
