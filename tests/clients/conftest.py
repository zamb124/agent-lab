"""Изолированный сервер речевых API на порту, назначенном ОС."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, AsyncIterator, Awaitable, Callable
from unittest.mock import patch

import pytest_asyncio
from aiohttp import web

from tests.fixtures.aiohttp_ephemeral import tcp_site_assigned_port

HandlerFn = Callable[[web.Request], Awaitable[web.StreamResponse]]


class FakeSpeechServer:
    """Локальный HTTP-сервер для эмуляции STT/TTS/VAD HTTP-провайдеров."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self._handlers: dict[tuple[str, str], HandlerFn] = {}
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.host: str = "127.0.0.1"
        self.port: int = 0

    def route(self, method: str, path: str, handler: HandlerFn) -> None:
        self._handlers[(method.upper(), path)] = handler

    @property
    def base_url(self) -> str:
        if self.port == 0:
            raise RuntimeError("FakeSpeechServer: server is not started")
        return f"http://{self.host}:{self.port}"

    async def start(self) -> None:
        app = web.Application()

        async def _dispatch(request: web.Request) -> web.StreamResponse:
            handler = self._handlers.get((request.method, request.path))
            if handler is None:
                return web.json_response(
                    {"error": "no handler", "method": request.method, "path": request.path},
                    status=404,
                )
            payload_record: dict[str, Any] = {
                "method": request.method,
                "path": request.path,
                "headers": dict(request.headers),
                "query": dict(request.query),
            }
            self.requests.append(payload_record)
            return await handler(request)

        app.router.add_route("*", "/{tail:.*}", _dispatch)

        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, host=self.host, port=0)
        await self._site.start()
        self.port = tcp_site_assigned_port(self._site)

    async def stop(self) -> None:
        if self._site is not None:
            await self._site.stop()
            self._site = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None


@pytest_asyncio.fixture
async def fake_speech_server() -> AsyncIterator[FakeSpeechServer]:
    server = FakeSpeechServer()
    await server.start()
    try:
        scope = SimpleNamespace(visitor_scope=None, user=SimpleNamespace(user_id="test"), active_company=SimpleNamespace(company_id="test"))
        with (patch("core.ai.inference.router_root", return_value=server.base_url + "/v1"),
              patch("core.ai.inference.get_context", return_value=scope)):
            yield server
    finally:
        await server.stop()
