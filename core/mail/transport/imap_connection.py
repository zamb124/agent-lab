"""Общая граница SDK, таймаутов и закрытия IMAP для команд и IDLE."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Protocol

import aioimaplib

from core.imports import typed_view
from core.logging import get_logger
from core.mail.imap_folders import ImapResponseLine


class ImapCommandResponse(Protocol):
    result: str
    lines: list[ImapResponseLine]


class _ImapProtocol(Protocol):
    transport: asyncio.BaseTransport | None
    conn_lost_cb: Callable[[Exception | None], None] | None
    capabilities: set[str] | frozenset[str] | list[str] | tuple[str, ...]


class _ImapSdk(Protocol):
    """Методы aioimaplib, которых нет в stub IMAP4_SSL."""

    timeout: float

    def has_capability(self, capability: str) -> bool: ...

    @property
    def protocol(self) -> _ImapProtocol: ...

    def namespace(self) -> Awaitable[ImapCommandResponse]: ...

    def list(self, reference_name: str, mailbox_pattern: str) -> Awaitable[ImapCommandResponse]: ...

    def status(self, mailbox: str, names: str) -> Awaitable[ImapCommandResponse]: ...

    def create(self, mailbox_name: str) -> Awaitable[ImapCommandResponse]: ...

    def append(
        self,
        message_bytes: bytes,
        mailbox: str = "INBOX",
        flags: str | None = None,
    ) -> Awaitable[ImapCommandResponse]: ...

    def select(self, mailbox: str) -> Awaitable[ImapCommandResponse]: ...

    def expunge(self) -> Awaitable[ImapCommandResponse]: ...


def imap_sdk(client: aioimaplib.IMAP4_SSL) -> _ImapSdk:
    return typed_view(client, aioimaplib.IMAP4_SSL, _ImapSdk)


_logger = get_logger(__name__)
_LOGOUT_TIMEOUT_SECONDS = 2.0


@asynccontextmanager
async def imap_exchange(client: aioimaplib.IMAP4_SSL, *, timeout: float | None = None) -> AsyncGenerator[None]:
    """Wake the waiting command on EOF. aioimaplib only notifies its callback."""
    protocol = imap_sdk(client).protocol
    previous = protocol.conn_lost_cb
    deadline = asyncio.timeout(timeout)
    disconnected = False

    def on_close(error: Exception | None) -> None:
        nonlocal disconnected
        disconnected = True
        if not deadline.expired():
            deadline.reschedule(0)
        if previous is not None:
            previous(error)

    try:
        async with deadline:
            protocol.conn_lost_cb = on_close
            yield
    except TimeoutError as exc:
        if disconnected:
            raise ConnectionError("IMAP connection closed") from exc
        raise
    finally:
        protocol.conn_lost_cb = previous


async def close_imap(client: aioimaplib.IMAP4_SSL) -> None:
    """LOGOUT после уже завершённой IMAP-операции.

    GreenMail и часть серверов не отвечают на LOGOUT или закрывают сокет
    первыми. Таймаут и обрыв — конец сессии, не ошибка уже выполненной
    операции. Любая другая ошибка протокола всплывает.
    """
    protocol = imap_sdk(client).protocol
    transport = protocol.transport
    if transport is None or transport.is_closing():
        return
    try:
        async with imap_exchange(client, timeout=_LOGOUT_TIMEOUT_SECONDS):
            _ = await client.logout()
    except ConnectionError:
        return
    except (TimeoutError, OSError) as exc:
        _logger.info(
            "imap.logout_closed",
            error_type=type(exc).__name__,
            detail=io_error_detail(exc),
        )
    finally:
        transport.close()


def io_error_detail(exc: Exception) -> str:
    # TimeoutError/OSError без сообщения дают пустой str(exc) — лог должен назвать причину.
    if str(exc):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "timeout"
    return type(exc).__name__


def abort_imap(client: aioimaplib.IMAP4_SSL) -> None:
    transport = imap_sdk(client).protocol.transport
    if transport is not None:
        transport.close()
