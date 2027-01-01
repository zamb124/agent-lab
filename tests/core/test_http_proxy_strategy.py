"""Тесты для программируемой стратегии прокси в HTTP клиенте."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import httpx2
import pytest
from linnex_native import normalized_http_origin

from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.http.client import ProxyStrategy, get_httpx_client, request_with_strategy
from core.http.egress_route_preference import (
    egress_prefer_proxy_delete,
    egress_prefer_proxy_get,
    egress_prefer_proxy_set,
    redis_key_for_origin,
)
from tests.core.http_proxy_helpers import (
    ClosedCallResponse,
    install_mock_httpx_client,
    live_proxy_configs,
    local_test_origin,
    proxied_transport,
)

# Use real loopback listeners, explicitly selecting the external routing policy.
_ORIGIN_HOST = "origin.example"


def _force_proxy(
    monkeypatch: pytest.MonkeyPatch,
    proxy_url: str,
    *,
    connect_timeout: float = 0.4,
) -> None:
    local_test_origin(monkeypatch)
    for proxy in live_proxy_configs():
        monkeypatch.setattr(proxy, "enabled", True)
        monkeypatch.setattr(proxy, "proxies", [proxy_url])
        monkeypatch.setattr(proxy, "connect_timeout", connect_timeout)


@asynccontextmanager
async def _serve_http(
    status_code: int,
    body: bytes,
    *,
    captured: list[bytes] | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
) -> AsyncIterator[int]:
    reason = "OK" if status_code == 200 else "Error"

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        headers = b""
        while True:
            line = await reader.readline()
            headers += line
            if line in (b"\r\n", b""):
                break
        length = 0
        for header in headers.split(b"\r\n"):
            if header.lower().startswith(b"content-length:"):
                length = int(header.split(b":", 1)[1].strip())
        payload = await reader.readexactly(length) if length else b""
        if captured is not None:
            captured.append(payload)
        head = (
            f"HTTP/1.1 {status_code} {reason}\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode()
        writer.write(head + body)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(handle, host, port)
    sockets = server.sockets
    if sockets is None or len(sockets) == 0:
        server.close()
        await server.wait_closed()
        raise RuntimeError("http test listener has no socket")
    bound_port = int(sockets[0].getsockname()[1])
    try:
        yield bound_port
    finally:
        server.close()
        await server.wait_closed()


class TestProxyStrategy:
    """Тесты стратегии прокси."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "strategy", [None, ProxyStrategy.DIRECT_ONLY, ProxyStrategy.DIRECT_FIRST, ProxyStrategy.PROXY_FIRST]
    )
    async def test_direct_without_proxy(
        self, monkeypatch: pytest.MonkeyPatch, strategy: ProxyStrategy | None,
    ) -> None:
        local_test_origin(monkeypatch)
        for config in live_proxy_configs():
            monkeypatch.setattr(config, "enabled", False)
        received: list[bytes] = []
        async with _serve_http(200, b"direct", captured=received) as port:
            url = f"http://{_ORIGIN_HOST}:{port}/x"
            if strategy is None:
                response = await request_with_strategy("GET", url)
            else:
                response = await request_with_strategy("GET", url, strategy=strategy)
        assert response.status_code == 200 and response.content == b"direct"
        assert received == [b""]

    @pytest.mark.parametrize("strategy,budget", [(ProxyStrategy.DIRECT_ONLY, 2), (ProxyStrategy.DIRECT_FIRST, 3)])
    async def test_direct_connection_budget(
        self, monkeypatch: pytest.MonkeyPatch, strategy: ProxyStrategy, budget: int
    ) -> None:
        for config in live_proxy_configs():
            monkeypatch.setattr(config, "enabled", False)
        calls = 0

        def refuse(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            raise httpx2.ConnectError("offline", request=request)

        install_mock_httpx_client(monkeypatch, refuse)
        with pytest.raises(httpx2.ConnectError, match="offline"):
            _ = await request_with_strategy("GET", "https://origin.example", strategy=strategy, direct_attempts=budget)
        assert calls == budget

    @pytest.mark.asyncio
    async def test_proxy_only_with_active_proxy(self, monkeypatch: pytest.MonkeyPatch):
        """Тест PROXY_ONLY - прокси активен."""
        async with _serve_http(200, b"via-proxy") as proxy_port:
            _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
            response = await request_with_strategy(
                "GET",
                f"http://{_ORIGIN_HOST}:1/x",
                strategy=ProxyStrategy.PROXY_ONLY,
                proxy_attempts=3,
                timeout=1.0,
            )
            assert response.status_code == 200
            await response.aclose()

    @pytest.mark.asyncio
    async def test_proxy_only_without_proxy_configured(self):
        """Тест PROXY_ONLY - прокси не настроен."""
        import httpx2

        with patch("core.http.client._platform_proxy_active", return_value=False):
            with pytest.raises(httpx2.ConnectError, match="Proxy requested but not configured"):
                await request_with_strategy(
                    "GET",
                    "https://example.com",
                    strategy=ProxyStrategy.PROXY_ONLY,
                    timeout=10.0,
                )

    @pytest.mark.asyncio
    async def test_direct_first_fallback_to_proxy(self, monkeypatch: pytest.MonkeyPatch):
        """Тест DIRECT_FIRST - прямой запрос не удался, fallback на прокси."""
        url = f"http://{_ORIGIN_HOST}:1/x"
        origin = normalized_http_origin(url)
        async with _serve_http(200, b"via-proxy") as proxy_port:
            _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
            try:
                response = await request_with_strategy(
                    "GET",
                    url,
                    strategy=ProxyStrategy.DIRECT_FIRST,
                    direct_attempts=1,
                    proxy_attempts=1,
                    timeout=1.0,
                )
                assert response.status_code == 200
                await response.aclose()
                assert await egress_prefer_proxy_get(origin) is True
            finally:
                await egress_prefer_proxy_delete(origin)

    @pytest.mark.asyncio
    async def test_direct_first_fallback_json_not_passed_to_httpx_client_ctor(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """POST json к Telegram: fallback на прокси не должен пробрасывать json в AsyncClient."""
        url = f"http://{_ORIGIN_HOST}:1/sendMessage"
        origin = normalized_http_origin(url)
        captured: list[bytes] = []
        async with _serve_http(200, b"ok", captured=captured) as proxy_port:
            _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
            try:
                response = await request_with_strategy(
                    "POST",
                    url,
                    strategy=ProxyStrategy.DIRECT_FIRST,
                    direct_attempts=1,
                    proxy_attempts=1,
                    timeout=1.0,
                    json={"chat_id": "-1", "text": "x"},
                )
                assert response.status_code == 200
                await response.aclose()
                assert captured == [b'{"chat_id":"-1","text":"x"}']
            finally:
                await egress_prefer_proxy_delete(origin)

    @pytest.mark.asyncio
    @pytest.mark.timeout(10)
    async def test_direct_first_fallback_to_direct_after_proxy(self, monkeypatch: pytest.MonkeyPatch):
        """Тест DIRECT_FIRST - прямой и прокси не удались, повторное прямое."""
        async with _serve_http(200, b"origin") as port:
            url = f"http://{_ORIGIN_HOST}:{port}/x"
            _force_proxy(monkeypatch, "http://127.0.0.1:9")
            attempts: list[str] = []
            original = httpx2.AsyncClient

            def factory(**kwargs: object) -> httpx2.AsyncClient:
                attempts.append("proxy" if proxied_transport(kwargs) else "direct")
                if len(attempts) <= 2:
                    def refused(request: httpx2.Request) -> httpx2.Response:
                        raise httpx2.ConnectError("refused", request=request)
                    return original(transport=httpx2.MockTransport(refused), trust_env=False)
                transport = kwargs["transport"]
                assert isinstance(transport, httpx2.AsyncBaseTransport)
                return original(transport=transport, trust_env=False)

            monkeypatch.setattr(httpx2, "AsyncClient", factory)
            response = await request_with_strategy(
                "GET", url, strategy=ProxyStrategy.DIRECT_FIRST, direct_attempts=1, proxy_attempts=1,
            )
            assert attempts == ["direct", "proxy", "direct"]
            assert response.status_code == 200 and response.content == b"origin"

    @pytest.mark.asyncio
    async def test_proxy_first_success_on_proxy(self, monkeypatch: pytest.MonkeyPatch):
        """Тест PROXY_FIRST - успешный запрос через прокси."""
        async with _serve_http(200, b"via-proxy") as proxy_port:
            _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
            response = await request_with_strategy(
                "GET",
                f"http://{_ORIGIN_HOST}:1/x",
                strategy=ProxyStrategy.PROXY_FIRST,
                proxy_attempts=1,
                direct_attempts=1,
                timeout=1.0,
            )
            assert response.status_code == 200
            await response.aclose()

    @pytest.mark.asyncio
    async def test_proxy_first_fallback_to_direct(self, monkeypatch: pytest.MonkeyPatch):
        """Тест PROXY_FIRST - прокси не удался, fallback на прямое."""
        async with _serve_http(200, b"direct") as port:
            _force_proxy(monkeypatch, "http://127.0.0.1:9")
            response = await request_with_strategy(
                "GET",
                f"http://{_ORIGIN_HOST}:{port}/x",
                strategy=ProxyStrategy.PROXY_FIRST,
                proxy_attempts=1,
                direct_attempts=1,
                timeout=1.0,
            )
            assert response.status_code == 200
            assert response.text == "direct"
            await response.aclose()

    @pytest.mark.asyncio
    async def test_get_httpx_client_rejects_proxy_kwarg(self):
        with pytest.raises(ValueError, match="unsupported keyword 'proxy'"):
            get_httpx_client(proxy=True)  # pyright: ignore[reportCallIssue]

    @pytest.mark.asyncio
    async def test_smart_direct_200_no_proxy_rotation(self):
        """SMART: при 200 сразу возвращаем ответ, без второй фазы."""
        with patch("core.http.client.SmartProxyClient._ranked_proxies") as mock_proxy_path:
            mock_resp = MagicMock()
            mock_resp.status_code = 200

            class FakeAsyncClient:
                def __init__(self, *args, **kwargs):
                    pass

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *args):
                    return None

                async def request(self, method, url, **kwargs):
                    return mock_resp

            with patch("core.http.client.httpx2.AsyncClient", FakeAsyncClient):
                with patch("core.http.client.egress_prefer_proxy_get", new_callable=AsyncMock, return_value=False):
                    with patch("core.http.client.egress_prefer_proxy_set", new_callable=AsyncMock):
                        async with get_httpx_client(timeout=10.0, strategy=ProxyStrategy.SMART) as client:
                            r = await client.request("GET", "https://api.example.com/x")

            assert r.status_code == 200
            mock_proxy_path.assert_not_called()

    @pytest.mark.asyncio
    async def test_smart_sticky_redis_prefers_proxy_first(self):
        """SMART: Redis говорит prefer proxy — сначала ротация прокси, без прямого запроса."""
        via_proxy = MagicMock()
        via_proxy.status_code = 200
        type(via_proxy).is_success = PropertyMock(return_value=True)

        with patch("core.http.client.egress_prefer_proxy_get", new_callable=AsyncMock, return_value=True):
            with patch("core.http.client.egress_prefer_proxy_set", new_callable=AsyncMock) as mock_set:
                with patch("core.http.client.SmartProxyClient._ranked_proxies", return_value=["http://127.0.0.1:9"]):
                    with patch("core.http.client.SmartProxyClient._attempt", return_value=via_proxy) as attempt:
                        with patch("core.http.client._platform_proxy_active", return_value=True):
                            async with get_httpx_client(timeout=10.0, strategy=ProxyStrategy.SMART) as client:
                                r = await client.request("GET", "https://api.example.com/x")

        assert r.status_code == 200
        attempt.assert_awaited_once()
        assert attempt.await_args is not None
        assert attempt.await_args.args[-1] == "http://127.0.0.1:9"
        mock_set.assert_awaited()

    @pytest.mark.asyncio
    async def test_egress_prefer_proxy_set_requires_ttl(self, monkeypatch: pytest.MonkeyPatch):
        """egress_prefer_proxy_set передаёт TTL в RedisClient.set."""
        origin = "https://ttl-check.example:443"
        for proxy in live_proxy_configs():
            monkeypatch.setattr(proxy, "enabled", True)
            monkeypatch.setattr(proxy, "proxies", ["http://127.0.0.1:9"])
            monkeypatch.setattr(proxy, "prefer_proxy_ttl_seconds", 120)
        try:
            await egress_prefer_proxy_set(origin)
            ttl = await RedisClient(get_settings().database.redis_url).ttl(redis_key_for_origin(origin))
            assert 60 < ttl <= 120
        finally:
            await egress_prefer_proxy_delete(origin)

    @pytest.mark.asyncio
    async def test_smart_403_retries_via_proxy_when_configured(self):
        """SMART: 403 напрямую, затем успех через platform proxy."""
        first = ClosedCallResponse(403)
        second = httpx2.Response(200)

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                self.proxy_kw = proxied_transport(kwargs)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def request(self, method, url, **kwargs):
                if self.proxy_kw is None:
                    return first
                return second

        mock_settings = MagicMock()
        mock_settings.proxy.enabled = True
        mock_settings.proxy.proxies = ["http://127.0.0.1:1"]
        mock_settings.proxy.connect_timeout = 15.0

        with patch("core.http.client.egress_prefer_proxy_get", new_callable=AsyncMock, return_value=False):
            with patch("core.http.client.egress_prefer_proxy_set", new_callable=AsyncMock):
                with patch("core.http.client.httpx2.AsyncClient", FakeAsyncClient):
                    with patch("core.http.client._platform_proxy_active", return_value=True):
                        with patch(
                            "core.http.client.SmartProxyClient._get_settings",
                            return_value=mock_settings,
                        ):
                            async with get_httpx_client(timeout=10.0, strategy=ProxyStrategy.SMART) as client:
                                r = await client.request("GET", "https://api.example.com/x")

        assert r.status_code == 200
        assert first.aclose_calls == 1

    @pytest.mark.asyncio
    async def test_smart_geo_400_retries_via_proxy_when_configured(self):
        """SMART: Google geo 400 напрямую, затем успех через platform proxy."""
        first = ClosedCallResponse(
            400,
            text=(
                '{"error":{"code":400,"message":"User location is not supported for the API use.",'
                '"status":"FAILED_PRECONDITION"}}'
            ),
        )
        second = httpx2.Response(200)

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                self.proxy_kw = proxied_transport(kwargs)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def request(self, method, url, **kwargs):
                if self.proxy_kw is None:
                    return first
                return second

        mock_settings = MagicMock()
        mock_settings.proxy.enabled = True
        mock_settings.proxy.proxies = ["http://127.0.0.1:1"]
        mock_settings.proxy.connect_timeout = 15.0

        with patch("core.http.client.egress_prefer_proxy_get", new_callable=AsyncMock, return_value=False):
            with patch("core.http.client.egress_prefer_proxy_set", new_callable=AsyncMock):
                with patch("core.http.client.httpx2.AsyncClient", FakeAsyncClient):
                    with patch("core.http.client._platform_proxy_active", return_value=True):
                        with patch(
                            "core.http.client.SmartProxyClient._get_settings",
                            return_value=mock_settings,
                        ):
                            async with get_httpx_client(timeout=10.0, strategy=ProxyStrategy.SMART) as client:
                                r = await client.request(
                                    "GET",
                                    "https://generativelanguage.googleapis.com/v1beta/openai/models",
                                )

        assert r.status_code == 200
        assert first.aclose_calls == 1

    @pytest.mark.asyncio
    async def test_smart_plain_400_does_not_retry_via_proxy(self):
        """SMART: обычный 400 без geo-маркеров не уходит в proxy."""
        first = ClosedCallResponse(400, text='{"error":{"message":"bad request"}}')

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                self.proxy_kw = proxied_transport(kwargs)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def request(self, method, url, **kwargs):
                return first

        with patch("core.http.client.egress_prefer_proxy_get", new_callable=AsyncMock, return_value=False):
            with patch(
                "core.http.client.SmartProxyClient._ranked_proxies",
                new_callable=AsyncMock,
            ) as mock_rotate:
                with patch("core.http.client.httpx2.AsyncClient", FakeAsyncClient):
                    with patch("core.http.client._platform_proxy_active", return_value=True):
                        async with get_httpx_client(timeout=10.0, strategy=ProxyStrategy.SMART) as client:
                            r = await client.request("GET", "https://api.example.com/x")

        assert r.status_code == 400
        mock_rotate.assert_not_called()
        assert first.aclose_calls == 0

    @pytest.mark.asyncio
    async def test_smart_403_no_proxy_when_not_configured(self):
        """SMART: 403 и прокси выключен — отдаём первый ответ."""
        first = ClosedCallResponse(403)

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def request(self, method, url, **kwargs):
                return first

        with patch("core.http.client.httpx2.AsyncClient", FakeAsyncClient):
            with patch("core.http.client._platform_proxy_active", return_value=False):
                async with get_httpx_client(timeout=10.0, strategy=ProxyStrategy.SMART) as client:
                    r = await client.request("GET", "https://api.example.com/x")

        assert r.status_code == 403
        assert first.aclose_calls == 0

    @pytest.mark.asyncio
    async def test_request_with_strategy_smart_delegates(self, monkeypatch: pytest.MonkeyPatch):
        """request_with_strategy(SMART) при 403 повторяет запрос через platform proxy."""
        async with _serve_http(403, b"blocked") as origin_port:
            url = f"http://{_ORIGIN_HOST}:{origin_port}/x"
            origin = normalized_http_origin(url)
            async with _serve_http(200, b"via-proxy") as proxy_port:
                _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
                try:
                    response = await request_with_strategy(
                        "GET",
                        url,
                        strategy=ProxyStrategy.SMART,
                        timeout=1.0,
                    )
                    assert response.status_code == 200
                    assert response.text == "via-proxy"
                    await response.aclose()
                finally:
                    await egress_prefer_proxy_delete(origin)

    @pytest.mark.asyncio
    async def test_unknown_strategy(self):
        """Тест неизвестной стратегии."""
        with pytest.raises(ValueError, match="Unknown strategy"):
            await request_with_strategy(
                "GET",
                "https://example.com",
                strategy="unknown",  # type: ignore
                timeout=10.0,
            )


class TestSmartProxyClientStrategyParity:
    """Контекстный клиент и разовые вызовы используют одну стратегию."""

    @pytest.mark.asyncio
    async def test_direct_first_falls_back_to_proxy(self, monkeypatch: pytest.MonkeyPatch):
        """DIRECT_FIRST через client.get: прямой connect падает, уходит в прокси и учится."""
        url = f"http://{_ORIGIN_HOST}:1/x"
        origin = normalized_http_origin(url)
        async with _serve_http(200, b"via-proxy") as proxy_port:
            _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
            try:
                async with get_httpx_client(
                    timeout=1.0, strategy=ProxyStrategy.DIRECT_FIRST
                ) as client:
                    response = await client.get(url)
                assert response.status_code == 200
                assert response.text == "via-proxy"
                await response.aclose()
                assert await egress_prefer_proxy_get(origin) is True
            finally:
                await egress_prefer_proxy_delete(origin)

    @pytest.mark.asyncio
    async def test_direct_first_raises_when_direct_and_proxy_fail(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """DIRECT_FIRST: прямой и прокси недоступны — ConnectError наружу после финального прямого."""
        _force_proxy(monkeypatch, "http://127.0.0.1:9", connect_timeout=0.2)
        async with get_httpx_client(
            timeout=1.0, strategy=ProxyStrategy.DIRECT_FIRST
        ) as client:
            with pytest.raises(httpx2.ConnectError):
                _ = await client.get(f"http://{_ORIGIN_HOST}:1/x")

    @pytest.mark.asyncio
    async def test_proxy_first_falls_back_to_direct(self, monkeypatch: pytest.MonkeyPatch):
        """PROXY_FIRST: прокси недоступен — fallback на прямое подключение."""
        async with _serve_http(200, b"direct") as port:
            _force_proxy(monkeypatch, "http://127.0.0.1:9", connect_timeout=0.2)
            async with get_httpx_client(
                timeout=1.0, strategy=ProxyStrategy.PROXY_FIRST
            ) as client:
                response = await client.get(f"http://{_ORIGIN_HOST}:{port}/x")
            assert response.status_code == 200
            assert response.text == "direct"
            await response.aclose()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("status", [403, 429, 451])
async def test_smart_never_replays_submitted_body(
    monkeypatch: pytest.MonkeyPatch, stream: bool, status: int
) -> None:
    received: list[bytes] = []
    forwarded: list[bytes] = []
    async with _serve_http(status, b"blocked", captured=received) as origin, _serve_http(
        200, b"duplicate", captured=forwarded
    ) as proxy:
        _force_proxy(monkeypatch, f"http://127.0.0.1:{proxy}")
        url = f"http://{_ORIGIN_HOST}:{origin}/model"
        async with get_httpx_client(strategy=ProxyStrategy.SMART) as client:
            if stream:
                async with client.stream("POST", url, content=b"paid") as response:
                    assert await response.aread() == b"blocked"
            else:
                response = await client.post(url, content=b"paid")
            assert response.status_code == status
    assert received == [b"paid"]
    assert forwarded == []


@pytest.mark.parametrize("redirect", [b"127.0.0.1", b"127.1", b"[::1]", b"10.0.0.1", b"frontend.svc.cluster.local"])
async def test_proxy_never_sees_internal_redirect(monkeypatch: pytest.MonkeyPatch, redirect: bytes) -> None:
    requests: list[bytes] = []

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(
                b"HTTP/1.1 302 Found\r\nLocation: http://" + redirect
                + b"/private\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
            await writer.drain()
        finally:
            writer.close()

    async with await asyncio.start_server(proxy, "127.0.0.1", 0) as listener:
        _force_proxy(monkeypatch, f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}")
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY, follow_redirects=True) as client:
            with pytest.raises(httpx2.InvalidURL):
                _ = await client.get("http://origin.example/")
    assert len(requests) == 1
    assert b"origin.example" in requests[0]
