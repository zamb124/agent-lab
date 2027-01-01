"""Loopback HTTP exchanges through the same asynchronous connector as Router."""

import asyncio
import gzip
from collections.abc import AsyncIterator
from ssl import create_default_context

import httpx2
import pytest
from aiohttp import web

from core.http.client import ProxyStrategy, get_httpx_client
from core.http.native_transport import NativeTransport
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server


async def test_native_upload_and_download_are_incremental() -> None:
    received = asyncio.Event()
    release = asyncio.Event()

    async def upload() -> AsyncIterator[bytes]:
        yield b"start"
        _ = await asyncio.wait_for(received.wait(), 3)
        yield b"end"

    async def exchange(request: web.Request) -> web.StreamResponse:
        assert await request.content.readexactly(5) == b"start"
        received.set()
        assert await request.read() == b"end"
        response = web.StreamResponse()
        _ = await response.prepare(request)
        await response.write(b"first")
        _ = await asyncio.wait_for(release.wait(), 3)
        await response.write(b"last")
        return response

    app = web.Application()
    _ = app.router.add_post("/", exchange)
    async with ephemeral_web_server(app) as url, get_httpx_client(timeout=5) as client:
        async with client.stream("POST", url, content=upload()) as response:
            assert response.status_code == 200
            chunks = response.aiter_raw()
            assert await anext(chunks) == b"first"
            release.set()
            assert b"".join([chunk async for chunk in chunks]) == b"last"


async def test_native_keepalive_redirect_cookies_and_headers() -> None:
    peers: list[asyncio.BaseTransport | None] = []

    async def redirect(request: web.Request) -> web.Response:
        peers.append(request.transport)
        response = web.Response(status=302, headers={"Location": "/result?a=1&a=2"})
        response.set_cookie("session", "local")
        response.set_cookie("region", "one")
        return response

    async def result(request: web.Request) -> web.Response:
        peers.append(request.transport)
        assert request.query.getall("a") == ["1", "2"]
        assert request.cookies == {"session": "local", "region": "one"}
        return web.Response(body=gzip.compress(b"payload"), headers={"Content-Encoding": "gzip"})

    app = web.Application()
    _ = app.router.add_get("/", redirect)
    _ = app.router.add_get("/result", result)
    async with ephemeral_web_server(app) as url, get_httpx_client(keepalive=True, follow_redirects=True) as client:
        for _ in range(2):
            response = await client.get(url)
            assert response.content == b"payload" and response.http_version == "HTTP/1.1"
            assert len(response.history) == 1
            assert len(response.history[0].headers.get_list("set-cookie")) == 2
    assert len(peers) == 4 and peers[0] is not None and all(peer is peers[0] for peer in peers)


@pytest.mark.parametrize("cancel", [True, False])
async def test_interrupted_response_closes_without_replaying_post(cancel: bool) -> None:
    received: list[bytes] = []
    waiting = asyncio.Event()
    disconnected = asyncio.Event()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _ = await reader.readuntil(b"\r\n\r\n")
            received.append(await reader.readexactly(4))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 300\r\n\r\npartial")
            await writer.drain()
            waiting.set()
            if cancel:
                _ = await reader.read()
        finally:
            writer.close()
            disconnected.set()

    async with await asyncio.start_server(handler, "127.0.0.1", 0) as listener:
        url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
        async with get_httpx_client(strategy=ProxyStrategy.SMART, keepalive=True, timeout=5) as client:
            response = asyncio.create_task(client.post(url, content=b"once"))
            _ = await asyncio.wait_for(waiting.wait(), 3)
            if cancel:
                _ = response.cancel()
                with pytest.raises(asyncio.CancelledError):
                    _ = await response
            else:
                with pytest.raises(httpx2.ReadError):
                    _ = await response
            _ = await asyncio.wait_for(disconnected.wait(), 3)
    assert received == [b"once"]


async def test_custom_tls_context_preserved_and_default_client_is_native(monkeypatch: pytest.MonkeyPatch) -> None:
    real = httpx2.AsyncClient
    context = create_default_context()
    seen: list[object] = []

    def observe(**options: object) -> httpx2.AsyncClient:
        seen.append(options.get("transport", options.get("verify")))
        return real(transport=httpx2.MockTransport(lambda _: httpx2.Response(200)))

    monkeypatch.setattr(httpx2, "AsyncClient", observe)
    async with get_httpx_client() as default, get_httpx_client(verify=context) as custom:
        _ = await default.get("http://localhost/")
        _ = await custom.get("http://localhost/")
    assert isinstance(seen[0], NativeTransport) and seen[1] is context


@pytest.mark.parametrize("cancel", [True, False])
async def test_cancelled_or_stalled_upload_stops_the_producer(cancel: bool) -> None:
    reading = asyncio.Event()
    closed = asyncio.Event()
    stop = asyncio.Event()
    received: list[bytes] = []

    async def upload() -> AsyncIterator[bytes]:
        try:
            yield b"start"
            _ = await stop.wait()
        finally:
            closed.set()

    async def handler(request: web.Request) -> web.Response:
        received.append(await request.content.readexactly(5))
        reading.set()
        _ = await stop.wait()
        return web.Response()

    app = web.Application()
    _ = app.router.add_post("/", handler)
    async with ephemeral_web_server(app) as url, get_httpx_client(timeout=5 if cancel else 0.4) as client:
        task = asyncio.create_task(client.post(url, content=upload()))
        try:
            _ = await asyncio.wait_for(reading.wait(), 3)
            if cancel:
                _ = task.cancel()
            with pytest.raises(asyncio.CancelledError if cancel else httpx2.ReadTimeout):
                _ = await asyncio.wait_for(task, 2)
            _ = await asyncio.wait_for(closed.wait(), 1)
        finally:
            stop.set()
    assert received == [b"start"]


async def test_explicit_wire_trace_is_isolated_from_native_pool() -> None:
    events: list[str] = []

    async def trace(event: str, _info: object) -> None:
        events.append(event)

    async def ok(_request: web.Request) -> web.Response:
        return web.Response(text="ok")

    app = web.Application()
    _ = app.router.add_get("/", ok)
    async with ephemeral_web_server(app) as url, get_httpx_client(keepalive=True) as client:
        _ = await client.get(url)
        _ = await client.get(url, extensions={"trace": trace})
        assert any(event.endswith("send_request_headers.started") for event in events)
        events.clear()
        _ = await client.get(url)
        assert events == []


async def test_progressing_upload_uses_an_idle_timeout() -> None:
    async def upload() -> AsyncIterator[bytes]:
        for _ in range(6):
            await asyncio.sleep(0.10)
            yield b"part"

    async def receive(request: web.Request) -> web.Response:
        return web.Response(body=await request.read())

    app = web.Application()
    _ = app.router.add_post("/", receive)
    async with ephemeral_web_server(app) as url, get_httpx_client(timeout=0.4) as client:
        response = await client.post(url, content=upload())
        assert response.content == b"part" * 6
