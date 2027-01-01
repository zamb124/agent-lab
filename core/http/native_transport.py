"""HTTPX request and response adapters for the platform's Rust connector."""

import asyncio
from collections.abc import AsyncIterable, AsyncIterator
from typing import override

import httpx2
import linnex_native

from core.http.proxy_pool import ConnectionTrace


def _transport_error(exc: linnex_native.TransportError, request: httpx2.Request) -> httpx2.TransportError:
    match str(exc):
        case "connect_timeout":
            return httpx2.ConnectTimeout("Connection timed out", request=request)
        case "connect":
            return httpx2.ConnectError("Connection failed", request=request)
        case "proxy":
            return httpx2.ProxyError("Proxy tunnel unavailable", request=request)
        case "read_timeout":
            return httpx2.ReadTimeout("Response timed out", request=request)
        case _:
            return httpx2.ReadError("Response interrupted", request=request)


class _Upload:
    """Keep ownership of the pending Python read when Rust drops its future."""

    def __init__(self, stream: AsyncIterable[bytes]) -> None:
        self._source: AsyncIterator[bytes] = aiter(stream)
        self._pending: asyncio.Task[bytes] | None = None
        self._closed: bool = False

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self

    async def __anext__(self) -> bytes:
        if self._closed:
            raise StopAsyncIteration
        self._pending = asyncio.current_task()
        try:
            return await anext(self._source)
        finally:
            self._pending = None

    async def aclose(self) -> None:
        self._closed = True
        pending = self._pending
        if pending is not None:
            _ = pending.cancel()
            _ = await asyncio.gather(pending, return_exceptions=True)


class _Body(httpx2.AsyncByteStream):
    def __init__(self, request: httpx2.Request, body: linnex_native.HttpBody) -> None:
        self._request: httpx2.Request = request
        self._body: linnex_native.HttpBody | None = body

    @override
    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            while self._body is not None:
                chunk = await self._body.chunk()
                if chunk is None:
                    return
                yield chunk
        except linnex_native.TransportError as exc:
            raise _transport_error(exc, self._request) from exc
        finally:
            await self.aclose()

    @override
    async def aclose(self) -> None:
        # Dropping the native body releases the connection even on a partial read.
        self._body = None


class NativeTransport(httpx2.AsyncBaseTransport):
    """The client owns cookies, redirects and auth. The connector never retries a request."""

    def __init__(self, proxy: str | None, connect_timeout: float, timeout: float) -> None:
        self.proxied: bool = proxy is not None
        self._client: linnex_native.HttpClient | None = linnex_native.HttpClient(connect_timeout, timeout, proxy)

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if self._client is None:
            raise RuntimeError("HTTP transport is closed")
        source: bytes | _Upload | None
        try:
            source = request.content or None
        except httpx2.RequestNotRead:
            if not isinstance(request.stream, AsyncIterable):
                raise TypeError("An asynchronous request stream is required") from None
            source = _Upload(request.stream)
        try:
            status, headers, version, elapsed, body = await self._client.send(
                request.method, str(request.url), request.headers.raw, source,
            )
        except linnex_native.TransportError as exc:
            raise _transport_error(exc, request) from exc
        finally:
            if isinstance(source, _Upload):
                await source.aclose()
        trace = request.extensions.get("trace")
        if isinstance(trace, ConnectionTrace):
            trace.sent = True
            trace.seconds = elapsed
        return httpx2.Response(
            status, headers=headers, stream=_Body(request, body), extensions={"http_version": version.encode("ascii")},
        )

    @override
    async def aclose(self) -> None:
        self._client = None
