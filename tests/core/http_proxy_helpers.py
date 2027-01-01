"""Вспомогательные фикстуры для тестов HTTP-клиента без сети."""

from __future__ import annotations

from collections.abc import Callable
from typing import override

import httpx2
import pytest

from core.config import get_settings
from core.config.models import ProxyConfig
from core.http.egress_route_preference import (
    egress_route_preference_is_installed,
    require_egress_route_preference,
)
from core.http.native_transport import NativeTransport

_ORIGINAL_ASYNC_CLIENT = httpx2.AsyncClient


def live_proxy_configs() -> list[ProxyConfig]:
    """Секции прокси, которые читают клиент и установленный prefer-proxy.

    Клиент всё ещё берёт ``get_settings().proxy``. Хранилище prefer-proxy держит
    секцию из DI приложения. Это разные объекты, пока процесс теста и приложение
    собраны из разных settings.
    """
    configs: list[ProxyConfig] = []
    if egress_route_preference_is_installed():
        configs.append(require_egress_route_preference().proxy)
    process_proxy = get_settings().proxy
    if all(config is not process_proxy for config in configs):
        configs.append(process_proxy)
    return configs


class ClosedCallResponse(httpx2.Response):
    """Считает aclose: у Response с уже прочитанным телом is_closed сразу True."""

    aclose_calls: int

    def __init__(self, status_code: int, *, text: str | None = None) -> None:
        if text is None:
            super().__init__(status_code)
        else:
            super().__init__(status_code, text=text)
        self.aclose_calls = 0

    @override
    async def aclose(self) -> None:
        self.aclose_calls += 1
        await super().aclose()


def unread_json_response(
    request: httpx2.Request,
    status_code: int,
    body: bytes,
) -> httpx2.Response:
    """HTTP-ответ со stream-телом, которое ещё не прочитали через aread()."""
    return httpx2.Response(
        status_code,
        headers={"content-type": "application/json"},
        stream=httpx2.ByteStream(body),
        request=request,
    )


def install_mock_httpx_client(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> None:
    """
    Подменяет httpx2.AsyncClient в core.http.client так, что по умолчанию
    используется MockTransport с переданным handler.
    """

    transport = httpx2.MockTransport(handler)

    def factory(*args: object, **kwargs: object) -> httpx2.AsyncClient:
        if isinstance(kwargs.get("transport"), NativeTransport) or "transport" not in kwargs:
            kwargs["transport"] = transport
        return _ORIGINAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(httpx2, "AsyncClient", factory)


def proxied_transport(options: dict[str, object]) -> NativeTransport | None:
    transport = options.get("transport")
    return transport if isinstance(transport, NativeTransport) and transport.proxied else None


def local_test_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remap the fixture's reserved host only for a direct, real connection."""
    send = NativeTransport.handle_async_request

    async def dial(self: NativeTransport, request: httpx2.Request) -> httpx2.Response:
        url = request.url
        if not self.proxied and url.host == "origin.example":
            request.url = url.copy_with(host="127.0.0.1")
        try:
            return await send(self, request)
        finally:
            request.url = url

    monkeypatch.setattr(NativeTransport, "handle_async_request", dial)
