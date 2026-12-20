"""Redis шины `platform:events`: одно соединение публикации и отдельные соединения чтения.

Блокирующий XREAD занимает соединение на весь BLOCK, поэтому читатель
получает своё соединение через ``open_reader`` и закрывает его сам.
Публикация и каталог живут на соединении компонента. Компонент собирает
DI из ``DatabaseConfig`` и ``EventsConfig``; процесс ставит его на время
жизни, вызов без этого падает.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Protocol, TypedDict

from core.clients.process_store import ProcessStore
from core.clients.redis_from_url import redis_client_from_url
from core.config.models import DatabaseConfig, EventsConfig
from core.logging import get_logger

logger = get_logger(__name__)

_SOCKET_CONNECT_TIMEOUT_S = 5
_SOCKET_TIMEOUT_MARGIN_S = 15


class _PendingEntry(TypedDict):
    times_delivered: int | str


_StreamEntry = tuple[str, dict[str, str]]
_StreamReadResult = list[tuple[str, list[_StreamEntry]]]
_AutoClaimResult = tuple[str, list[_StreamEntry], list[str]]


class PlatformEventsConnection(Protocol):
    def hset(self, name: str, *, mapping: dict[str, str]) -> Awaitable[int]: ...

    def hgetall(self, name: str) -> Awaitable[dict[str, str]]: ...

    def hdel(self, name: str, *keys: str) -> Awaitable[int]: ...

    def xadd(
        self,
        name: str,
        fields: dict[str, str],
        *,
        maxlen: int,
        approximate: bool,
        idmp: tuple[str, bytes] | None = None,
    ) -> Awaitable[str | bytes]: ...

    def xread(
        self,
        streams: dict[str, str],
        count: int,
        block: int,
    ) -> Awaitable[_StreamReadResult]: ...

    def xreadgroup(
        self,
        groupname: str,
        consumername: str,
        streams: dict[str, str],
        count: int,
        block: int,
    ) -> Awaitable[_StreamReadResult]: ...

    def xgroup_create(
        self,
        name: str,
        groupname: str,
        id: str,
        mkstream: bool,
    ) -> Awaitable[bool]: ...

    def xack(self, name: str, groupname: str, *ids: str) -> Awaitable[int]: ...

    def xpending_range(
        self,
        name: str,
        groupname: str,
        min: str,
        max: str,
        count: int,
    ) -> Awaitable[list[_PendingEntry]]: ...

    def xautoclaim(
        self,
        name: str,
        groupname: str,
        consumername: str,
        min_idle_time: int,
        start_id: str,
        count: int,
    ) -> Awaitable[_AutoClaimResult]: ...

    def aclose(self) -> Awaitable[None]: ...


class PlatformEventsRedis:
    """Соединения шины процесса: публикация общая, чтение — отдельное на читателя."""

    def __init__(self, database: DatabaseConfig, events: EventsConfig) -> None:
        redis_url = database.redis_url.strip()
        if redis_url == "":
            raise ValueError("database.redis_url is required for platform events")
        self._redis_url: str = redis_url
        self.consumer_block_ms: int = events.consumer_block_ms
        self.autoclaim_idle_ms: int = events.autoclaim_idle_ms
        self.stream_maxlen: int = events.stream_maxlen
        self._socket_timeout: int = events.consumer_block_ms // 1000 + _SOCKET_TIMEOUT_MARGIN_S
        self._client: PlatformEventsConnection | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    def open_reader(self) -> PlatformEventsConnection:
        """Новое соединение для XREAD/XREADGROUP. Вызывающий закрывает его сам.

        ``socket_timeout`` больше ``consumer_block_ms``: BLOCK ждёт ответ на
        сервере до ``block``, меньший timeout превращает пустой цикл в
        TimeoutError и лишний reconnect.
        """
        return self._open()

    async def hset(self, name: str, *, mapping: dict[str, str]) -> int:
        return await self._publish().hset(name, mapping=mapping)

    async def hgetall(self, name: str) -> dict[str, str]:
        return await self._publish().hgetall(name)

    async def hdel(self, name: str, *keys: str) -> int:
        return await self._publish().hdel(name, *keys)

    async def xadd(
        self,
        name: str,
        fields: dict[str, str],
        *,
        maxlen: int,
        approximate: bool,
        idmp: tuple[str, bytes] | None = None,
    ) -> str | bytes:
        return await self._publish().xadd(
            name,
            fields,
            maxlen=maxlen,
            approximate=approximate,
            idmp=idmp,
        )

    async def aclose(self) -> None:
        client = self._client
        client_loop = self._client_loop
        self._client = None
        self._client_loop = None
        if client is None:
            return
        running = asyncio.get_running_loop()
        if client_loop is not None and client_loop is not running:
            logger.warning("platform_events.redis_close_skipped_foreign_loop")
            return
        await client.aclose()

    def _publish(self) -> PlatformEventsConnection:
        loop = asyncio.get_running_loop()
        if self._client is not None and self._client_loop is loop:
            return self._client
        if self._client is not None:
            logger.warning(
                "platform_events.redis_client_loop_changed",
                previous_closed=self._client_loop is None or self._client_loop.is_closed(),
            )
            self._client = None
            self._client_loop = None
        self._client = self._open()
        self._client_loop = loop
        logger.info("platform_events.redis_client_initialized")
        return self._client

    def _open(self) -> PlatformEventsConnection:
        return redis_client_from_url(
            PlatformEventsConnection,
            self._redis_url,
            decode_responses=True,
            socket_connect_timeout=_SOCKET_CONNECT_TIMEOUT_S,
            socket_timeout=self._socket_timeout,
        )


_installed: ProcessStore[PlatformEventsRedis] = ProcessStore("PlatformEventsRedis")


def install_platform_events_redis(component: PlatformEventsRedis) -> None:
    _installed.install(component)


def reset_platform_events_redis() -> None:
    _installed.reset()


def platform_events_redis_is_installed() -> bool:
    return _installed.installed()


def require_platform_events_redis() -> PlatformEventsRedis:
    return _installed.require()
