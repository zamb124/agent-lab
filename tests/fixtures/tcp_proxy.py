"""TCP-прокси для реальных соединений UI и почтовых сервисов.

Передаёт байты без подмены. Можно остановить запрос или ответ на границе
первого события SSE, затем разорвать текущие соединения и вернуть сеть.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Literal

type StreamCut = Literal["before-request", "before-headers", "before-first-event", "after-first-event"]
type ResponseCut = StreamCut | Literal["before-body", "before-reply"]


class TcpProxy:
    """Простой байтовый форвардер с рубильником: break/heal на живых соединениях."""

    def __init__(self, *, test_scope: str | None = None, release: asyncio.Event | None = None) -> None:
        self._release: asyncio.Event | None = release
        self.connected: asyncio.Event = asyncio.Event()
        self.connections: int = 0
        self._test_scope: str | None = test_scope
        self._server: asyncio.Server | None = None
        self._target: tuple[str, int] | None = None
        self._broken: bool = False
        self._pipes: set[asyncio.Task[None]] = set()
        self.port: int = 0
        self._cut_marker: bytes | None = None
        self.intercepted: asyncio.Event = asyncio.Event()
        self._cut_at: ResponseCut = "before-headers"
        self.matched_requests: int = 0
        self.first_event: bytes = b""

    def hold_next_stream(self, request_marker: bytes, *, at: ResponseCut) -> None:
        """Удержать запрос, начало любого ответа, тело HTTP или первый кадр SSE."""
        self._cut_marker = request_marker
        self.matched_requests = 0
        self.intercepted.clear()
        self._cut_at = at
        self.first_event = b""

    async def _hold_response(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, chunk: bytes,
    ) -> None:
        if self._cut_at == "before-reply":
            self.intercepted.set()
            await asyncio.Future[None]()
        response = bytearray(chunk)
        while len(response) <= 1_048_576:
            headers, separator, body = response.partition(b"\r\n\r\n")
            if separator and self._cut_at == "before-body":
                # Отдаём статус до обрыва. Иначе Chromium может прозрачно повторить
                # запрос при закрытии ранее использованного keep-alive соединения.
                writer.write(headers + separator)
                await writer.drain()
                self.first_event = bytes(headers.split(b"\r\n", 1)[0])
                self.intercepted.set()
                await asyncio.Future[None]()
            event = re.search(rb"data: *([^\r\n]+)\r?\n\r?\n", body)
            if separator and event:
                self.first_event = event[1]
                if self._cut_at == "before-first-event":
                    writer.write(headers + separator)
                elif self._cut_at == "after-first-event":
                    writer.write(headers + separator + body[:event.end()])
                await writer.drain()
                self.intercepted.set()
                await asyncio.Future[None]()
            part = await reader.read(65536)
            if not part:
                return
            response.extend(part)

    async def start(self, target_host: str, target_port: int) -> str:
        self._target = (target_host, target_port)
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        sock = self._server.sockets[0] if self._server.sockets else None
        if sock is None:
            raise RuntimeError("tcp proxy: listening socket missing")
        self.port = sock.getsockname()[1]
        return f"http://127.0.0.1:{self.port}"

    async def close(self) -> None:
        self.break_network()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        _ = await asyncio.gather(*self._pipes, return_exceptions=True)

    def break_network(self) -> None:
        """Рубильник выключен: живые пары умирают reset'ом, новые — accept+close."""
        self._broken = True
        for pipe in list(self._pipes):
            _ = pipe.cancel()

    def heal_network(self) -> None:
        self._broken = False

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._broken or self._target is None:
            writer.close()
            return
        self.connections += 1
        self.connected.set()
        task = asyncio.get_running_loop().create_task(self._pipe(reader, writer))
        self._pipes.add(task)
        task.add_done_callback(self._pipes.discard)

    async def _pipe(
        self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
    ) -> None:
        target_host, target_port = self._target if self._target is not None else ("", 0)
        try:
            if self._release is not None:
                _ = await self._release.wait()
            upstream_reader, upstream_writer = await asyncio.open_connection(
                target_host, target_port
            )
        except asyncio.CancelledError:
            client_writer.close()
            raise
        except OSError:
            client_writer.close()
            return

        cut = False
        prefix = b""

        async def forward(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter, close: Callable[[], None]
        ) -> None:
            nonlocal cut, prefix
            try:
                while not self._broken:
                    chunk = await reader.read(65536)
                    if not chunk:
                        break
                    marker = self._cut_marker
                    if writer is upstream_writer and marker:
                        window = prefix + chunk
                        # Считаем и прозрачные повторы браузера на новом соединении.
                        matches = window.count(marker)
                        first = matches > 0 and not self.matched_requests
                        self.matched_requests += matches
                        if first:
                            cut = True
                            if self._cut_at == "before-request":
                                self.intercepted.set()
                                await asyncio.Future[None]()
                        prefix = window[1 - len(marker):] if len(marker) > 1 else b""
                    if writer is client_writer and cut:
                        await self._hold_response(reader, writer, chunk)
                        break
                    writer.write(chunk)
                    await writer.drain()
            except OSError, asyncio.CancelledError:
                pass
            finally:
                close()

        writers: list[asyncio.StreamWriter] = [client_writer, upstream_writer]

        def close_pair() -> None:
            for stream in writers:
                try:
                    stream.close()
                except OSError:
                    pass

        if self._test_scope:
            # The ACP binary has no test-only headers. Scope every request to this worker.
            try:
                first = await client_reader.readuntil(b"\r\n")
                upstream_writer.write(
                    first
                    + f"X-Test-Scope: {self._test_scope}\r\nConnection: close\r\n".encode("ascii")
                )
            except OSError, asyncio.IncompleteReadError:
                close_pair()
                return
        _ = await asyncio.gather(
            forward(client_reader, upstream_writer, close_pair),
            forward(upstream_reader, client_writer, close_pair),
        )


def target_of(host_url: str) -> tuple[str, int]:
    """`http://127.0.0.1:8010` → ('127.0.0.1', 8010) — прокси поддерживает только loopback."""
    rest = host_url.split("://", 1)[-1].split("/", 1)[0]
    host, _, port = rest.partition(":")
    return host, int(port or "80")
