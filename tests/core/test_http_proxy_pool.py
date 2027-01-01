"""Proxy policy and HTTP transport tests. No external targets or credentials."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx2
import pytest

from core.http.client import ProxyStrategy, get_httpx_client
from core.http.proxy_pool import ConnectionTrace, ProxyPool, approved_proxies, proxy_pool
from tests.core.http_proxy_helpers import live_proxy_configs


def test_proxy_approval_deduplicates_before_ranking_and_honours_destination() -> None:
    routes = [
        "https://first:secret@Proxy.test:443", "https://rotated:other@proxy.test.",
        "http://tunnel.test:3128", "http://127.0.0.1:8080", "socks5://socks.test:1080",
    ]
    proxy, local = approved_proxies(routes).values()
    assert proxy.username == "first" and proxy.server == "https://proxy.test"
    assert not proxy.connect_only and "secret" not in repr(proxy)
    assert local.server == "http://127.0.0.1:8080"
    assert list(approved_proxies(routes, allow_http_connect=True, secure_destination=False).values()) == [local]
    secure, tunnel, loopback = approved_proxies(routes, allow_http_connect=True).values()
    assert (secure, loopback) == (proxy, local)
    assert tunnel.connect_only and tunnel.server == "http://tunnel.test:3128"


def test_speed_failure_cooldown_and_expiry() -> None:
    now = 0.0
    pool = ProxyPool(lambda: now, ttl=60)
    urls = ["slow", "fast", "fast/", "slow"]
    assert pool.routes("a", urls, 3) == ["slow", "fast"]
    pool.record("a", "slow", 0.08)
    assert pool.routes("a", urls, 1) == ["fast"]
    pool.record("a", "fast", 0.01)
    pool.record("a", "fast", 0.15)
    assert pool.routes("a", urls, 3) == ["fast", "slow"]
    assert pool.routes("b", urls, 1) == ["slow"]
    pool.record("a", "fast", None)
    assert pool.routes("a", urls, 3) == ["slow", "fast"]
    now += 6
    assert pool.routes("a", urls, 1) == ["fast"]
    pool.record("a", "fast", 0.02)
    assert pool.routes("a", urls, 1) == ["fast"]
    now += 61
    assert pool.routes("a", urls, 1) == ["slow"]
    assert urls == ["slow", "fast", "fast/", "slow"]


def test_limited_stats_and_late_failure_attributed_to_correct_route() -> None:
    pool = ProxyPool(capacity=2)
    first, second = pool.routes("a", ["x", "y"], 2)
    pool.record("a", second, 0.01)
    pool.record("a", first, None)
    assert pool.routes("a", ["x", "y"], 2) == ["y", "x"]
    pool.record("b", "z", 0.05)
    pool.record("c", "w", 0.01)
    assert pool.routes("a", ["x", "y"], 2) == ["x", "y"]


async def test_trace_excludes_response_and_respects_existing_hook() -> None:
    events: list[str] = []
    now = 0.0

    async def existing(name: str, _info: dict[str, object]) -> None:
        events.append(name)

    extensions = {"trace": existing}
    trace = ConnectionTrace(extensions, lambda: now)
    await trace("connection.connect_tcp.started", {})
    now = 0.01
    await trace("http11.send_request_headers.started", {"request": SimpleNamespace(method=b"CONNECT")})
    assert not trace.sent
    now = 0.04
    await trace("http2.send_request_headers.started", {"request": SimpleNamespace(method=b"POST")})
    now = 40
    await trace("http2.receive_response_headers.complete", {})
    assert trace.sent and trace.seconds == 0.04 and len(events) == 4
    assert extensions == {"trace": existing}
    reused = ConnectionTrace(None)
    await reused("http11.send_request_headers.started", {})
    assert reused.seconds is None


@asynccontextmanager
async def proxy_server(status: int, hits: list[str]) -> AsyncGenerator[str]:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            hits.append(headers.split(b"\r\n", 1)[0].decode())
            writer.write(f"HTTP/1.1 {status} Test\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok".encode())
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


def configure(monkeypatch: pytest.MonkeyPatch, urls: list[str]) -> None:
    for proxy in live_proxy_configs():
        monkeypatch.setattr(proxy, "enabled", True)
        monkeypatch.setattr(proxy, "proxies", urls)


async def test_standalone_client_reuses_session_and_starts_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    hits: list[str] = []
    attempts: list[str] = []

    async def direct(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request.url.path)
        if request.url.path == "/offline":
            raise httpx2.ConnectError("unreachable", request=request)
        if request.url.path == "/lost":
            assert request.headers["cookie"] == "session=direct"
            raise httpx2.ReadError("lost response", request=request)
        return httpx2.Response(403, headers={"set-cookie": "session=direct; Path=/"})

    async with proxy_server(200, hits) as proxy:
        configure(monkeypatch, [proxy])
        async with get_httpx_client(
            base_url="http://sender.example", transport=httpx2.MockTransport(direct),
            keepalive=True, remember_route=False,
        ) as client:
            assert (await client.post("/offline")).status_code == 200
            assert (await client.post("/denied")).status_code == 403
            with pytest.raises(httpx2.ReadError, match="lost response"):
                _ = await client.post("/lost")
    assert attempts == ["/offline", "/denied", "/lost"]
    assert hits == ["POST http://sender.example/offline HTTP/1.1"]


@pytest.mark.parametrize("stream", [True, False])
async def test_smart_read_timeout_rotates_only_bodyless_reads(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    hits: list[str] = []
    direct: list[str] = []

    async def stalled(request: httpx2.Request) -> httpx2.Response:
        direct.append(request.method)
        raise httpx2.ReadTimeout("no response", request=request)

    async def first_proxy_stalled(response: httpx2.Response) -> None:
        if len(hits) == 1:
            raise httpx2.ReadTimeout("proxy stalled", request=response.request)

    async with proxy_server(200, hits) as first, proxy_server(200, hits) as second:
        configure(monkeypatch, [first, second])
        async with get_httpx_client(
            strategy=ProxyStrategy.SMART, remember_route=False, transport=httpx2.MockTransport(stalled),
            event_hooks={"response": [first_proxy_stalled]},
        ) as client:
            url = "http://images.example/file"
            for method in ("POST", "GET"):
                with pytest.raises(httpx2.ReadTimeout, match="no response"):
                    _ = await client.request(method, url, content=b"never replay")
            assert not hits
            if stream:
                async with client.stream("GET", url) as response:
                    assert await response.aread() == b"ok"
            else:
                assert (await client.get(url)).content == b"ok"
    assert direct == ["POST", "GET", "GET"]
    assert hits == ["GET http://images.example/file HTTP/1.1"] * 2


@pytest.mark.parametrize("stream", [True, False])
async def test_real_proxy_order_and_trace(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    a: list[str] = []
    b: list[str] = []
    origin = "http://vendor.example:80"
    async with proxy_server(200, a) as slow, proxy_server(200, b) as fast:
        configure(monkeypatch, [slow, fast])
        proxy_pool.record(origin, slow, 0.2)
        proxy_pool.record(origin, fast, 0.001)
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY, base_url="http://vendor.example") as client:
            if stream:
                async with client.stream("GET", "/v1") as response:
                    assert await response.aread() == b"ok"
            else:
                assert (await client.get("/v1")).text == "ok"
        assert not a and b == ["GET http://vendor.example/v1 HTTP/1.1"]
        # The real transport must refresh the estimate rather than just selecting the route.
        configure(monkeypatch, [fast, slow])
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY) as second:
            assert (await second.get("http://second.example/v1")).status_code == 200
        assert proxy_pool.routes("http://second.example:80", [fast, slow], 1) == [slow]


async def test_proxy_only_empty_and_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    configure(monkeypatch, [])
    async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY) as client:
        with pytest.raises(httpx2.ConnectError, match="not configured"):
            _ = await client.get("https://vendor.example")
    a: list[str] = []
    b: list[str] = []
    async with proxy_server(407, a) as one, proxy_server(200, b) as two:
        configure(monkeypatch, [one, one, two])
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY, proxy_attempts=1) as client:
            assert (await client.get("http://first.example")).status_code == 407
        assert len(a) == 1 and not b
        configure(monkeypatch, [one, one, two])
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY) as client:
            assert (await client.get("http://vendor.example")).status_code == 200
        assert len(a) == 2 and len(b) == 1


async def test_failed_tunnel_does_not_send_model_body(monkeypatch: pytest.MonkeyPatch) -> None:
    hits: list[str] = []
    async with proxy_server(407, hits) as one, proxy_server(502, hits) as two:
        configure(monkeypatch, [one, one, two])
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY) as client:
            with pytest.raises(httpx2.ConnectError, match="tunnel"):
                _ = await client.post("https://vendor.example/v1", json={"input": "test"})
        assert hits == ["CONNECT vendor.example:443 HTTP/1.1"] * 2


async def test_invalid_entries_and_internal_destination(monkeypatch: pytest.MonkeyPatch) -> None:
    hits: list[str] = []
    async with proxy_server(200, hits) as good:
        configure(monkeypatch, ["", "bad-url", "http://invalid:bad", "https://bad.example?key=private", good])
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY, proxy_attempts=1) as client:
            assert (await client.get("http://vendor.example")).status_code == 200
            with pytest.raises(httpx2.ConnectError, match="internal destination"):
                _ = await client.get(good)
            with pytest.raises(httpx2.ConnectError, match="internal destination"):
                async with client.stream("GET", good):
                    pytest.fail("proxy-only must never silently connect directly")
    assert len(hits) == 1


@pytest.mark.parametrize("stream", [True, False])
async def test_connect_error_after_transmission_never_replays(stream: bool) -> None:
    hits: list[str] = []

    async def fail_after_send(response: httpx2.Response) -> None:
        raise httpx2.ConnectError("callback failed", request=response.request)

    async with proxy_server(200, hits) as url, get_httpx_client(
        strategy=ProxyStrategy.DIRECT_ONLY, event_hooks={"response": [fail_after_send]}
    ) as client:
        with pytest.raises(httpx2.ReadError, match="after request transmission"):
            if stream:
                async with client.stream("POST", url, content=b"once"):
                    pytest.fail("callback must interrupt the request")
            else:
                _ = await client.post(url, content=b"once")
    assert hits == ["POST / HTTP/1.1"]


@pytest.mark.parametrize("explicit", [True, False])
async def test_client_closes_all_outstanding_streams(explicit: bool) -> None:
    hits: list[str] = []
    async with proxy_server(200, hits) as url:
        async with get_httpx_client(strategy=ProxyStrategy.DIRECT_ONLY) as client:
            streams = [client.stream("GET", url) for _ in range(2)]
            responses = [await stream.__aenter__() for stream in streams]
            assert all(not response.is_closed for response in responses)
            if explicit:
                await client.aclose()
                assert all(response.is_closed for response in responses)
        assert all(response.is_closed for response in responses)
        for stream in streams:
            await stream.close_response()
    assert len(hits) == 2


@pytest.mark.parametrize("host", [
    "127.0.0.2", "172.31.10.5", "[::1]", "[fd00::200]", "localhost.", "company.localhost",
    "service.team.svc", "service.team.svc.cluster.local", "model.internal", "inference",
])
async def test_only_proxy_never_receives_local_target(host: str, monkeypatch: pytest.MonkeyPatch) -> None:
    hits: list[str] = []
    async with proxy_server(200, hits) as proxy:
        configure(monkeypatch, [proxy])
        async with get_httpx_client(strategy=ProxyStrategy.PROXY_ONLY) as client:
            with pytest.raises(httpx2.ConnectError, match="internal destination"):
                _ = await client.get(f"http://{host}/health")
        assert not hits


@pytest.mark.parametrize("additional", [0, 64])
def test_concurrent_probe_does_not_displace_fastest_known_route(additional: int) -> None:
    from concurrent.futures import ThreadPoolExecutor

    now = 0.0
    pool = ProxyPool(lambda: now)
    routes = ["warm", "cold", "fast", *(f"fresh-{i}" for i in range(additional))]
    pool.record("origin", "warm", 0.25)
    pool.record("origin", "fast", 0.01)

    def choose(_: int) -> str:
        return pool.routes("origin", routes, 1)[0]

    with ThreadPoolExecutor(max_workers=8) as threads:
        picks = list(threads.map(choose, range(64)))
    assert picks.count("cold") == 1 and picks.count("fast") == 63
    assert pool.routes("origin", ["cold"], 1) == ["cold"]
    if additional:
        assert pool.routes("other", routes, 1) == ["warm"]
        assert pool.routes("other", routes, 1) == ["cold"]
        pool.record("origin", "cold", 0.08)
        assert choose(0) == "fresh-0"
        assert choose(1) == "fast"
        assert pool.routes("origin", routes, 3) == ["fast", "cold", "warm"]
        pool.record("origin", "fresh-0", None)
        assert choose(2) == "fresh-1"
        now += 6
        assert choose(3) == "fresh-0"
        assert choose(4) == "fast"
        return
    assert pool.routes("origin", routes, 0) == []
    now += 6
    assert pool.routes("origin", routes, 3) == ["cold", "fast", "warm"]
    pool.record("origin", "cold", 0.002)
    assert pool.routes("origin", routes, 3) == ["cold", "fast", "warm"]
    pool.record("origin", "cold", None)
    assert pool.routes("origin", routes, 3) == ["fast", "warm", "cold"]
    now += 6
    assert choose(0) == "cold"
    assert choose(1) == "fast"

@pytest.mark.parametrize("seconds", [-0.1, float("inf"), float("nan")])
def test_invalid_duration_cannot_replace_last_measurement(seconds: float) -> None:
    pool = ProxyPool()
    pool.record("origin", "a", 0.15)
    pool.record("origin", "b", 0.02)
    with pytest.raises(ValueError, match="connection duration"):
        pool.record("origin", "a", seconds)
    assert pool.routes("origin", ["a", "b"], 2) == ["b", "a"]
