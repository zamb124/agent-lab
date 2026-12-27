"""IMAP IDLE session поверх aioimaplib."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Final, Protocol, final

import aioimaplib

from core.imports import typed_view
from core.mail.exceptions import MailTransportError
from core.mail.models import MailIdleWake, MailIdleWakeKind
from core.mail.transport.imap_connection import (
    abort_imap,
    close_imap,
    imap_exchange,
    io_error_detail,
)

ImapIdlePush = list[bytes] | bytes | bytearray | str

# DONE/LOGOUT на полуживом соединении не должны висеть дольше этого окна.
_IDLE_FINISH_TIMEOUT_S = 5.0


class _ImapIdleOps(Protocol):
    def idle_start(self, timeout: float = ...) -> Awaitable[asyncio.Future[aioimaplib.Response]]: ...

    def wait_server_push(self) -> Awaitable[ImapIdlePush]: ...

    def idle_done(self) -> None: ...


def classify_idle_push(raw: str) -> MailIdleWakeKind:
    upper = raw.upper()
    if "BYE" in upper:
        return MailIdleWakeKind.BYE
    if "EXISTS" in upper:
        return MailIdleWakeKind.EXISTS
    if "RECENT" in upper:
        return MailIdleWakeKind.RECENT
    if "EXPUNGE" in upper:
        return MailIdleWakeKind.EXPUNGE
    return MailIdleWakeKind.OTHER


@final
class MailIdleSession:
    """Долгая IMAP SELECT + IDLE. Caller владеет lifecycle (aclose).

    ``idle_start`` возвращает future pending IDLE-команды: она завершается
    только после DONE и ответа сервера. LOGOUT при живой IDLE-команде —
    protocol abort с пустым текстом, поэтому каждый выход из IDLE ждёт
    завершения команды, а при обрыве сокет закрывается без повторного LOGOUT.
    """

    def __init__(self, client: aioimaplib.IMAP4_SSL, *, mailbox: str) -> None:
        self._connection = client
        self._client: Final[_ImapIdleOps] = typed_view(client, aioimaplib.IMAP4_SSL, _ImapIdleOps)
        self._mailbox: Final[str] = mailbox
        self._closed: bool = False

    @property
    def mailbox(self) -> str:
        return self._mailbox

    async def wait_wake(self, *, timeout_seconds: float) -> MailIdleWake:
        if self._closed:
            raise MailTransportError("MailIdleSession already closed")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        phase = "start"
        idle: asyncio.Future[aioimaplib.Response] | None = None
        wake: MailIdleWake | None = None
        try:
            async with imap_exchange(self._connection, timeout=_IDLE_FINISH_TIMEOUT_S):
                # Один таймер ожидания push. Таймер SDK не должен оставить STOP в очереди.
                idle = await self._client.idle_start(timeout=timeout_seconds + _IDLE_FINISH_TIMEOUT_S)
            phase = "wait"
            try:
                async with imap_exchange(self._connection, timeout=timeout_seconds):
                    push = await self._client.wait_server_push()
            except TimeoutError:
                wake = MailIdleWake(kind=MailIdleWakeKind.TIMEOUT, raw="")
            else:
                if isinstance(push, list):
                    raw = " ".join(item.decode("utf-8", errors="replace") for item in push)
                elif isinstance(push, str):
                    raw = push
                else:
                    raw = bytes(push).decode("utf-8", errors="replace")
                wake = MailIdleWake(kind=classify_idle_push(raw), raw=raw)
                if wake.kind == MailIdleWakeKind.BYE:
                    self._abort(idle)
                    return wake
            phase = "done"
            async with imap_exchange(self._connection, timeout=_IDLE_FINISH_TIMEOUT_S):
                if not idle.done():
                    self._client.idle_done()
                _ = await idle
        except asyncio.CancelledError:
            self._abort(idle)
            raise
        except Exception as exc:
            self._abort(idle)
            if wake is not None and wake.kind in {
                MailIdleWakeKind.EXISTS, MailIdleWakeKind.RECENT, MailIdleWakeKind.EXPUNGE
            }:
                return wake
            raise MailTransportError(f"IMAP IDLE {phase} failed: {io_error_detail(exc)}") from exc
        return wake

    def _abort(self, idle: asyncio.Future[aioimaplib.Response] | None) -> None:
        self._closed = True
        if idle is not None:
            if not idle.done():
                _ = idle.cancel()
            elif not idle.cancelled():
                _ = idle.exception()
        abort_imap(self._connection)

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await close_imap(self._connection)
        except Exception as exc:
            raise MailTransportError(f"IMAP IDLE logout failed: {io_error_detail(exc)}") from exc
