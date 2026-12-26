"""Один прокси Centrifugo для браузера и нативных WebView.

`ws.effect.ts` на локальных HTTP-хостах (*.localhost, *.lvh.me) открывает
`ws://<host>:8000/connection/websocket` — dev-инстанс Centrifugo. Тестовый стек
держит свой Centrifugo (CENTRIFUGO_WS_URL, по умолчанию :19000) под тестовым
JWT-секретом. Прокси слушает :8000 на loopback и перенаправляет кадры на
тестовый endpoint — аналог ingress в проде, где `/realtime/connection/websocket`
ведёт на Centrifugo: реальное сетевое соединение, без перехвата протокола
Playwright (`route_web_socket`) и без подмены транспорта.

На HTTPS маршрут входит в общий TLS-шлюз. Локальный прокси принадлежит
координатору и переживает выход любого из воркеров pytest.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import cast

from aiohttp import WSMsgType, web
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed
from websockets.typing import Subprotocol

from tests.realtime.centrifugo_ws import CENTRIFUGO_WS_URL, parse_frames


async def _pump(source: web.WebSocketResponse, upstream: ClientConnection) -> None:
    async for message in source:
        if message.type in (WSMsgType.TEXT, WSMsgType.BINARY):
            await upstream.send(cast(str | bytes, message.data))
        elif message.type == WSMsgType.ERROR:
            raise ConnectionError("WebSocket read failed") from source.exception()


async def _deliver(
    upstream: ClientConnection, client: web.WebSocketResponse, connected: Callable[[], None] | None,
) -> None:
    async for message in upstream:
        if isinstance(message, str):
            await client.send_str(message)
        else:
            await client.send_bytes(message)
        if connected is not None:
            for frame in parse_frames(message):
                result = frame.get("connect")
                if isinstance(result, dict) and result.get("client"):
                    connected()
                    connected = None
                    break


async def relay_centrifugo(
    request: web.Request, *, connected: Callable[[], None] | None = None,
) -> web.WebSocketResponse:
    """Forward frames unchanged. A successful Centrifugo connect is distinct from HTTP 101."""
    offered = request.headers.get("Sec-WebSocket-Protocol", "")
    protocols = [Subprotocol(v.strip()) for v in offered.split(",") if v.strip()]
    async with connect(CENTRIFUGO_WS_URL, subprotocols=protocols or None, ping_interval=None, max_size=None, proxy=None) as upstream:
        selected = [upstream.subprotocol] if upstream.subprotocol else []
        # No permessage-deflate on the loopback leg. A shielded compression
        # task can otherwise outlive the browser when the relay is cancelled.
        client = web.WebSocketResponse(protocols=selected, max_msg_size=0, compress=False)
        _ = await client.prepare(request)
        tasks = (asyncio.create_task(_pump(client, upstream)), asyncio.create_task(_deliver(upstream, client, connected)))
        try:
            done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (ConnectionClosed, ConnectionError):
            _ = await client.close(code=1011)
        finally:
            for task in tasks:
                _ = task.cancel()
            _ = await asyncio.gather(*tasks, return_exceptions=True)
            _ = await client.close()
        return client


@asynccontextmanager
async def browser_gateway() -> AsyncIterator[str]:
    app = web.Application()
    _ = app.router.add_get("/connection/websocket", relay_centrifugo)
    runner = web.AppRunner(app, shutdown_timeout=5)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 8000).start()
        yield "ws://127.0.0.1:8000/connection/websocket"
    finally:
        await runner.cleanup()
