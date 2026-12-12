"""Контролируемый TCP-прокси — разрыв/восстановление сети драйвера для chaos-тестов.

Браузер ходит в платформу напрямую, драйвер — через прокси: разрыв прокси эмулирует
машину пользователя, потерявшую сеть, пока платформа и браузерная сессия живут.
Разорванный прокси принимает соединение и тут же закрывает — клиент получает
connection reset, ровно транспортную ошибку выдернутого кабеля без бесконечного
timeout'а.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable


class TcpProxy:
    """Простой байтовый форвардер с рубильником: break/heal на живых соединениях."""

    def __init__(self) -> None:
        self._server: asyncio.Server | None = None
        self._target: tuple[str, int] | None = None
        self._broken: bool = False
        self._pipes: set[asyncio.Task[None]] = set()
        self.port: int = 0

    async def start(self, target_host: str, target_port: int) -> str:
        self._target = (target_host, target_port)
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        sock = self._server.sockets[0] if self._server.sockets else None
        if sock is None:
            raise RuntimeError("tcp proxy: listening socket missing")
        self.port = sock.getsockname()[1]
        return f"http://127.0.0.1:{self.port}"

    async def close(self) -> None:
        self._broken = True
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        for pipe in list(self._pipes):
            pipe.cancel()

    def break_network(self) -> None:
        """Рубильник выключен: живые пары умирают reset'ом, новые — accept+close."""
        self._broken = True
        for pipe in list(self._pipes):
            pipe.cancel()

    def heal_network(self) -> None:
        self._broken = False

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._broken or self._target is None:
            writer.close()
            return
        task = asyncio.get_running_loop().create_task(self._pipe(reader, writer))
        self._pipes.add(task)
        task.add_done_callback(self._pipes.discard)

    async def _pipe(self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
        target_host, target_port = self._target if self._target is not None else ("", 0)
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection(target_host, target_port)
        except OSError:
            client_writer.close()
            return

        async def forward(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter, close: Callable[[], None]
        ) -> None:
            try:
                while not self._broken:
                    chunk = await reader.read(65536)
                    if not chunk:
                        break
                    writer.write(chunk)
                    await writer.drain()
            except (OSError, asyncio.CancelledError):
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

        await asyncio.gather(
            forward(client_reader, upstream_writer, close_pair),
            forward(upstream_reader, client_writer, close_pair),
        )


def target_of(host_url: str) -> tuple[str, int]:
    """`http://127.0.0.1:8010` → ('127.0.0.1', 8010) — прокси поддерживает только loopback."""
    rest = host_url.split("://", 1)[-1].split("/", 1)[0]
    host, _, port = rest.partition(":")
    return host, int(port or "80")
