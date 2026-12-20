"""Один прокси Centrifugo для браузера и нативных WebView.

`ws.effect.ts` на локальных HTTP-хостах (*.localhost, *.lvh.me) открывает
`ws://<host>:8000/connection/websocket` — dev-инстанс Centrifugo. Тестовый стек
держит свой Centrifugo (CENTRIFUGO_WS_URL, по умолчанию :19000) под тестовым
JWT-секретом. Прокси слушает :8000 на loopback и перенаправляет кадры на
тестовый endpoint — аналог ingress в проде, где `/realtime/connection/websocket`
ведёт на Centrifugo: реальное сетевое соединение, без перехвата протокола
Playwright (`route_web_socket`) и без подмены транспорта.

На HTTPS маршрут входит в общий TLS-шлюз. Браузерный прокси работает в отдельном daemon-потоке со своим event loop: будь он на
session-loop воркера pytest, занятый тестом loop голодал бы и WS-кадры
остальных xdist-воркеров вставали бы в очередь за его задачами.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import threading
from collections.abc import Callable
from typing import cast

from aiohttp import WSMsgType, web
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed
from websockets.typing import Subprotocol

from tests.realtime.centrifugo_ws import CENTRIFUGO_WS_URL, parse_frames

logger = logging.getLogger(__name__)

_LISTEN_PORT = 8000
_HEALTH_PATH = "/__ui_e2e_ws_health"
_HEALTH_BODY = "ui-e2e-centrifugo-ws-proxy"

_proxy_loop: asyncio.AbstractEventLoop | None = None
_stop: asyncio.Event | None = None
_proxy_thread: threading.Thread | None = None
_proxy_foreign_owned = False
_bind_done = threading.Event()
_bind_error: OSError | None = None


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
        client = web.WebSocketResponse(protocols=selected, max_msg_size=0)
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


async def _health(_request: web.Request) -> web.Response:
    return web.Response(text=_HEALTH_BODY)


def _thread_main() -> None:
    """Тело daemon-потока прокси: свой event loop, независимый от воркера."""

    async def _main() -> None:
        global _proxy_loop, _stop, _bind_error
        _proxy_loop = asyncio.get_running_loop()
        app = web.Application()
        _ = app.router.add_get(_HEALTH_PATH, _health)
        _ = app.router.add_get("/connection/websocket", relay_centrifugo)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            # Только IPv4: bind «localhost» под гонкой воркеров
            # фрагментируется по семьям (::1 одному, 127.0.0.1 другому) —
            # проигравший raise-ит и закрывает свой частичный bind.
            # Браузер по Happy Eyeballs сам перебирает ::1 → 127.0.0.1.
            await web.TCPSite(runner, "127.0.0.1", _LISTEN_PORT).start()
        except OSError as exc:
            await runner.cleanup()
            _bind_error = exc
            _bind_done.set()
            return
        _stop = asyncio.Event()
        logger.info("ui e2e ws proxy: localhost:%s", _LISTEN_PORT)
        _bind_done.set()
        try:
            _ = await _stop.wait()
        finally:
            await runner.cleanup()

    asyncio.run(_main())


async def _foreign_owner_holds_port() -> bool | None:
    """Состояние порта :8000: ``True`` — чужой (dev-стек, иной процесс),
    ``False`` — тестовый прокси слушает, ``None`` — никто не ответил
    (поток победившего воркера ещё поднимается).

    Проверяет обе loopback-семьи: winner мог забиндить только одну,
    когда вторая уже занята."""
    from httpx2 import AsyncClient

    answers: list[bool] = []
    for base_url in (
        f"http://127.0.0.1:{_LISTEN_PORT}",
        f"http://[::1]:{_LISTEN_PORT}",
    ):
        try:
            # trust_env=False: healthz loopback не должен уходить через
            # HTTP(S)_PROXY окружения — иначе ответ внешнего прокси
            # принимается за «чужого» владельца порта.
            async with AsyncClient(
                base_url=base_url, timeout=5.0, trust_env=False
            ) as http:
                resp = await http.get(_HEALTH_PATH)
            answers.append(
                resp.status_code != 200 or resp.text != _HEALTH_BODY
            )
        except Exception:
            continue
    if not answers:
        return None
    # Хотя бы одна семья ответила правильным healthz → это тестовый
    # прокси; все ответы чужие → владелец посторонний.
    return all(answers)


async def ensure_centrifugo_ws_proxy() -> None:
    """Идемпотентно поднимает прокси :8000 → тестовый Centrifugo.

    Порт общий для всех xdist-воркеров (браузеры всех воркеров ходят на
    `*.localhost:8000` → 127.0.0.1): первый воркер поднимает прокси в
    daemon-потоке, остальные проверяют healthz и переиспользуют его.
    """
    global _proxy_thread, _proxy_foreign_owned, _bind_error
    if _stop is not None and _proxy_thread is not None and _proxy_thread.is_alive():
        return
    if _proxy_foreign_owned:
        # Владелец мог завершиться раньше остальных xdist-воркеров. Не
        # открываем следующую страницу с заведомо недоступным realtime.
        healthz = await _foreign_owner_holds_port()
        if healthz is False:
            return
        if healthz is True:
            raise RuntimeError(f"UI E2E: порт {_LISTEN_PORT} занят другим сервисом")
        _proxy_foreign_owned = False
    if _proxy_thread is not None and _proxy_thread.is_alive():
        return
    _bind_done.clear()
    _bind_error = None
    _proxy_thread = threading.Thread(
        target=_thread_main,
        daemon=True,
        name="ui-e2e-centrifugo-ws-proxy",
    )
    _proxy_thread.start()

    # Ждём либо свой bind, либо healthz прокси другого воркера — в
    # daemon-потоке он не зависит от занятости наших asyncio-loop'ов.
    deadline = asyncio.get_running_loop().time() + 30
    while True:
        if _bind_done.is_set() and _bind_error is None:
            return
        healthz = await _foreign_owner_holds_port()
        if healthz is False:
            _proxy_foreign_owned = True
            return
        if (
            healthz is True
            # При одновременном старте xdist порт уже занят победителем,
            # но его первый ответ мог не успеть прийти до таймаута healthz.
            or (_bind_error is not None and _bind_error.errno != errno.EADDRINUSE)
            or asyncio.get_running_loop().time() > deadline
        ):
            raise RuntimeError(
                f"UI E2E: localhost:{_LISTEN_PORT} не отвечает как тестовый Centrifugo-прокси"
            ) from _bind_error
        await asyncio.sleep(0.2)


async def stop_centrifugo_ws_proxy() -> None:
    """Гасит прокси, если его держит поток этого процесса."""
    global _stop, _proxy_loop
    if _stop is None or _proxy_loop is None:
        return
    _ = _proxy_loop.call_soon_threadsafe(_stop.set)
    _stop = None
    _proxy_loop = None
