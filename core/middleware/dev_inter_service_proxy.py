"""
Прокси первого сегмента пути для локальной разработки без общего ingress.

Ответ upstream пересылается потоком (httpx2 send(stream=True), Starlette StreamingResponse),
чтобы SSE и крупные тела не буферизовались целиком в памяти на стороне прокси.

В development/test при Host localhost или *.lvh.me запрос пересылается на URL из server.*_service_url.
Если текущий процесс уже обслуживает этот сервис (первый сегмент пути совпадает с именем процесса
или с публичным префиксом из _PREFIX_TO_SERVICE_URL_KEY, например office и /documents/...), прокси не используется.
GET/OPTIONS /frontend/api/platform/brand тоже локальный на любом сервисе (create_service_app
монтирует platform_brand на всех процессах) — иначе одиночный `scripts/dev/run.py flows` уходит
в 502 на frontend:8002 и SPA падает без window.__PLATFORM_BRAND__.

OnlyOffice: префиксы /web-apps, /common, /cache, /fonts, /sdkjs, /downloadfile, /command и пути
/{semver}-{hex}/web-apps/..., /{semver}-{hex}/sdkjs/..., /{semver}-{hex}/sdkjs-plugins/...,
/{semver}-{hex}/fonts/...,
/{semver}-{hex}/doc/... (co-editing), /{semver}-{hex}/themes.json,
/{semver}-{hex}/plugins.json, /{semver}-{hex}/document_editor_service_worker.js
при server.document_server_dev_upstream_url проксируются на Document Server. Host к upstream — тот же, что у браузера (shell),
иначе DS подставляет netloc контейнера в подписанные URL (/cache/...) и ловится CORS.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, override
from urllib.parse import urlparse

import httpx2
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.types import ASGIApp as StarletteASGIApp
from starlette.types import Receive, Scope, Send

from core.config import get_settings
from core.identity.mcp_access import DISCOVERY_PATHS
from core.identity.mcp_clients import RESOURCE_PATH
from core.imports import lazy_module
from core.logging import get_log_context, get_logger
from core.types import (
    ASGIApp,
    ASGIReceive,
    ASGIScope,
    ASGISend,
    ASGIWebSocketAcceptMessage,
    ASGIWebSocketCloseMessage,
    ASGIWebSocketSendBytesMessage,
    ASGIWebSocketSendTextMessage,
)
from core.utils.domain import is_local

if TYPE_CHECKING:
    import websockets
    from websockets import exceptions as ws_errors
    from websockets import frames as ws_frames
    from websockets import typing as ws_types
else:
    websockets = lazy_module("websockets")
    ws_errors = lazy_module("websockets.exceptions")
    ws_frames = lazy_module("websockets.frames")
    ws_types = lazy_module("websockets.typing")

logger = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-Id"
TRACE_ID_HEADER = "X-Trace-Id"

# Первый сегмент пути для прокси на другой локальный сервис. Исключение: browser (8009) —
# только межсервисные вызовы по URL из settings, без префикса в shell (см. infrastructure.mdc).
_SERVICE_PREFIXES: tuple[str, ...] = (
    "flows",
    "networkle",
    "rag",
    "sync",
    "voice",
    "documents",
    "frontend",
    "sandbox",
    "worktracker",
    "secrets",
    "wiki",
    "realtime",
    "scheduler",
    "geo",
)

# Где публичный первый сегмент пути не совпадает с ключом get_service_url / SERVER__*_SERVICE_URL.
_PREFIX_TO_SERVICE_URL_KEY: dict[str, str] = {
    "documents": "office",
}

_ONLYOFFICE_STATIC_SEGMENTS: frozenset[str] = frozenset(
    {"web-apps", "common", "cache", "fonts", "dictionaries", "sdkjs", "sdkjs-plugins"},
)

# Сессии редактора: POST/GET у корня хоста DS, не под /web-apps/
_ONLYOFFICE_DS_ROOT_SEGMENTS: frozenset[str] = frozenset(
    {"command", "downloadfile"},
)

# DS (7.3+): под /{semver}-{hex}/ — web-apps, sdkjs, sdkjs-plugins, fonts, doc и root-assets редактора.
_ONLYOFFICE_VERSIONED_DS_PREFIX: re.Pattern[str] = re.compile(
    r"^/[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]+/(?:(?:web-apps|sdkjs|sdkjs-plugins|fonts|dictionaries|doc)(?:/|$)|(?:themes|plugins)\.json$|document_editor_service_worker\.js$)",
    re.IGNORECASE,
)


def _is_onlyoffice_upstream_path(path: str) -> bool:
    parts = [p for p in path.split("/") if p]
    if parts and parts[0] in _ONLYOFFICE_STATIC_SEGMENTS:
        return True
    if parts and parts[0] in _ONLYOFFICE_DS_ROOT_SEGMENTS:
        return True
    return _ONLYOFFICE_VERSIONED_DS_PREFIX.match(path) is not None


def _is_local_target_for_process(first_path_segment: str, process_service_name: str) -> bool:
    """True — запрос с таким первым сегментом должен обработать текущий процесс без HTTP-прокси."""
    if first_path_segment == process_service_name:
        return True
    if _PREFIX_TO_SERVICE_URL_KEY.get(first_path_segment) == process_service_name:
        return True
    return False


def _is_process_local_shared_path(path: str) -> bool:
    """Пути, смонтированные на каждом сервисе через create_service_app — без прокси на frontend."""
    return path == "/frontend/api/platform/brand" or path.startswith(
        "/frontend/api/platform/brand/"
    )


_HOP_BY_HOP_REQUEST: frozenset[str] = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)

_EXCLUDED_RESPONSE_HEADERS: frozenset[str] = frozenset(
    {
        "connection",
        "content-encoding",
        "content-length",
        "keep-alive",
        "transfer-encoding",
        "server",
    }
)

_TEXT_REWRITE_CONTENT_MARKERS: tuple[str, ...] = (
    "text/",
    "javascript",
    "json",
    "xml",
)


def _public_origin_from_host(scheme: str, host: str) -> str:
    raw_scheme = (scheme or "http").strip().lower()
    public_scheme = "https" if raw_scheme in ("https", "wss") else "http"
    return f"{public_scheme}://{host.strip()}"


def _should_rewrite_text_response(content_type: str | None) -> bool:
    ct = (content_type or "").lower()
    return any(marker in ct for marker in _TEXT_REWRITE_CONTENT_MARKERS)


def _rewrite_upstream_origin_text(text: str, *, upstream_origin: str, public_origin: str) -> str:
    src = upstream_origin.strip().rstrip("/")
    dst = public_origin.strip().rstrip("/")
    if not src or not dst or src == dst:
        return text
    out = text
    for source, target in _origin_rewrite_pairs(src, dst):
        out = out.replace(source, target)
        # Some OnlyOffice JSON/config strings escape slashes.
        out = out.replace(source.replace("/", "\\/"), target.replace("/", "\\/"))
    return out


def _origin_rewrite_pairs(upstream_origin: str, public_origin: str) -> tuple[tuple[str, str], ...]:
    upstream = urlparse(upstream_origin)
    public = urlparse(public_origin)
    if not upstream.scheme or not upstream.netloc or not public.scheme or not public.netloc:
        return ((upstream_origin, public_origin),)

    source_netlocs = [upstream.netloc]
    if upstream.hostname in ("localhost", "127.0.0.1"):
        alt_host = "127.0.0.1" if upstream.hostname == "localhost" else "localhost"
        port = f":{upstream.port}" if upstream.port else ""
        alt_netloc = f"{alt_host}{port}"
        if alt_netloc not in source_netlocs:
            source_netlocs.append(alt_netloc)

    scheme_pairs = [(upstream.scheme, public.scheme)]
    if upstream.scheme == "http":
        scheme_pairs.append(("ws", "wss" if public.scheme == "https" else "ws"))
    elif upstream.scheme == "https":
        scheme_pairs.append(("wss", "wss" if public.scheme == "https" else "ws"))
    elif upstream.scheme == "ws":
        scheme_pairs.append(("http", "https" if public.scheme == "wss" else "http"))
    elif upstream.scheme == "wss":
        scheme_pairs.append(("https", "https" if public.scheme == "wss" else "http"))

    pairs: list[tuple[str, str]] = []
    for source_scheme, target_scheme in scheme_pairs:
        target = f"{target_scheme}://{public.netloc}"
        for source_netloc in source_netlocs:
            source = f"{source_scheme}://{source_netloc}"
            if source != target and (source, target) not in pairs:
                pairs.append((source, target))
    return tuple(pairs)


class DevInterServiceProxyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: StarletteASGIApp, *, service_name: str) -> None:
        super().__init__(app)
        self._service_name: str = service_name
        self._transport: httpx2.AsyncHTTPTransport | None = None

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "lifespan":
            await super().__call__(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            if self._transport is not None:
                await self._transport.aclose()
                self._transport = None

    async def _forward_http(
        self,
        request: Request,
        *,
        upstream_base: str,
        path: str,
        upstream_host: str,
        rewrite_origin_from: str | None = None,
        rewrite_origin_to: str | None = None,
    ) -> Response:
        base = upstream_base.rstrip("/")
        parsed = urlparse(base)
        if not parsed.netloc:
            raise RuntimeError(f"Invalid upstream base: {upstream_base!r}")

        query = request.url.query
        upstream = f"{base}{path}"
        if query:
            upstream = f"{upstream}?{query}"

        forward_headers: list[tuple[str, str]] = []
        seen_lower: set[str] = set()
        for key, value in request.headers.items():
            lk = key.lower()
            if lk in _HOP_BY_HOP_REQUEST:
                continue
            if lk == "host":
                continue
            forward_headers.append((key, value))
            seen_lower.add(lk)
        forward_headers.append(("host", upstream_host))

        log_ctx = get_log_context()
        if "x-request-id" not in seen_lower:
            request_id = log_ctx.get("request_id")
            if isinstance(request_id, str) and request_id.strip():
                forward_headers.append((REQUEST_ID_HEADER, request_id.strip()))
        if "x-trace-id" not in seen_lower:
            trace_id = log_ctx.get("trace_id")
            if isinstance(trace_id, str) and trace_id.strip():
                forward_headers.append((TRACE_ID_HEADER, trace_id.strip()))

        body = await request.body()

        # One editor loads hundreds of assets. Pool connections without sharing
        # an HTTP client's cookie jar across users or company subdomains.
        if self._transport is None:
            self._transport = httpx2.AsyncHTTPTransport(trust_env=False)
        try:
            httpx_request = httpx2.Request(
                request.method,
                upstream,
                headers=forward_headers,
                content=body if body else None,
                extensions={"timeout": httpx2.Timeout(120.0).as_dict()},
            )
            upstream_response = await self._transport.handle_async_request(httpx_request)
        except httpx2.RequestError as e:
            logger.warning(
                "dev_proxy.upstream_failed",
                upstream=f"{base}{path}",
                **{"exception.message": str(e), "exception.type": type(e).__name__},
            )
            hint = (
                f"Inter-service dev proxy: нет HTTP-ответа от {base}.\n"
            )
            return Response(
                content=hint.encode("utf-8"),
                status_code=502,
                media_type="text/plain; charset=utf-8",
            )

        out_headers: dict[str, str] = {}
        for key, value in upstream_response.headers.items():
            if key.lower() in _EXCLUDED_RESPONSE_HEADERS:
                continue
            out_headers[key] = value

        logger.debug(
            "dev_proxy.forwarded",
            http_method=request.method,
            http_path=path,
            upstream=upstream,
            http_status_code=upstream_response.status_code,
        )

        if (
            rewrite_origin_from
            and rewrite_origin_to
            and _should_rewrite_text_response(
                upstream_response.headers["content-type"]
                if "content-type" in upstream_response.headers
                else None
            )
        ):
            try:
                body = await upstream_response.aread()
            finally:
                await upstream_response.aclose()
            text = body.decode("utf-8", errors="replace")
            rewritten = _rewrite_upstream_origin_text(
                text,
                upstream_origin=rewrite_origin_from,
                public_origin=rewrite_origin_to,
            )
            return Response(
                content=rewritten.encode("utf-8"),
                status_code=upstream_response.status_code,
                headers=out_headers,
            )

        async def body_iter() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream_response.aiter_bytes():
                    yield chunk
            finally:
                await upstream_response.aclose()

        return StreamingResponse(
            body_iter(),
            status_code=upstream_response.status_code,
            headers=out_headers,
        )

    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        if settings.server.env not in ("development", "test"):
            return await call_next(request)

        host = request.headers.get("host")
        if host is None or host == "" or not is_local(host):
            return await call_next(request)

        path = request.url.path
        parts = [p for p in path.split("/") if p]
        if not parts:
            return await call_next(request)

        target = parts[0]
        if path == RESOURCE_PATH:
            target = "flows"
        elif path in DISCOVERY_PATHS:
            target = "frontend"
        if _is_onlyoffice_upstream_path(path):
            ds_config = settings.server.document_server_dev_upstream_url
            if ds_config is None or ds_config.strip() == "":
                return await call_next(request)
            ds_base = ds_config.strip().rstrip("/")
            parsed_ds = urlparse(ds_base)
            if not parsed_ds.netloc:
                raise RuntimeError(f"Invalid server.document_server_dev_upstream_url: {ds_base!r}")
            client_host = host.strip()
            public_origin = _public_origin_from_host(request.url.scheme, client_host)
            return await self._forward_http(
                request,
                upstream_base=ds_base,
                path=path,
                upstream_host=client_host,
                rewrite_origin_from=f"{parsed_ds.scheme}://{parsed_ds.netloc}",
                rewrite_origin_to=public_origin,
            )

        if _is_process_local_shared_path(path):
            return await call_next(request)

        if target not in _SERVICE_PREFIXES:
            return await call_next(request)

        if _is_local_target_for_process(target, self._service_name):
            return await call_next(request)

        url_key = _PREFIX_TO_SERVICE_URL_KEY.get(target, target)
        base = settings.server.get_service_url(url_key).rstrip("/")
        parsed = urlparse(base)
        if not parsed.netloc:
            raise RuntimeError(f"Invalid service URL {url_key} (path {target}): {base!r}")

        upstream_host = host.strip()

        return await self._forward_http(
            request,
            upstream_base=base,
            path=path,
            upstream_host=upstream_host,
        )


_WS_HOP_BY_HOP: frozenset[str] = frozenset(
    {
        "host",
        "connection",
        "upgrade",
        "sec-websocket-key",
        "sec-websocket-version",
        "sec-websocket-extensions",
        "sec-websocket-accept",
        "sec-websocket-protocol",
    }
)


def _upstream_close_code(code: int | None) -> int:
    """ASGI disconnects may carry a local status that cannot be sent on the wire."""
    if code is None or code == 1005:
        return 1000
    try:
        ws_frames.Close(code, "").check()
    except ws_errors.ProtocolError:
        return 1001
    return code


class DevInterServiceWsProxyMiddleware:
    """Pure ASGI middleware: проксирует WebSocket-апгрейды первого сегмента
    пути на upstream-сервис в development/test. Для HTTP пропускает дальше.

    Параллельно с `DevInterServiceProxyMiddleware` (он только HTTP).
    Без неё WS-апгрейды на чужой сервис из браузера получают 403/404,
    т.к. handler смонтирован только в целевом процессе.
    """

    def __init__(self, app: ASGIApp, *, service_name: str) -> None:
        self.app: ASGIApp = app
        self._service_name: str = service_name

    async def __call__(self, scope: ASGIScope, receive: ASGIReceive, send: ASGISend) -> None:
        if scope["type"] != "websocket":
            return await self.app(scope, receive, send)

        settings = get_settings()
        if settings.server.env not in ("development", "test"):
            return await self.app(scope, receive, send)

        headers = scope.get("headers")
        if headers is None:
            raise RuntimeError("ASGI websocket scope missing headers")

        host = ""
        for k, v in headers:
            if k.decode("latin-1").lower() == "host":
                host = v.decode("latin-1")
                break
        if not is_local(host):
            return await self.app(scope, receive, send)

        path = scope.get("path")
        if path is None:
            raise RuntimeError("ASGI websocket scope missing path")
        parts = [p for p in path.split("/") if p]
        if not parts:
            return await self.app(scope, receive, send)

        target = parts[0]
        rewrite_origin_from: str | None = None
        rewrite_origin_to: str | None = None
        if _is_onlyoffice_upstream_path(path):
            ds_config = settings.server.document_server_dev_upstream_url
            if ds_config is None or ds_config.strip() == "":
                return await self.app(scope, receive, send)
            base = ds_config.strip().rstrip("/")
            parsed_base = urlparse(base)
            if not parsed_base.netloc:
                raise RuntimeError(f"Invalid WebSocket upstream for path {path}: {base!r}")
            client_host = host.strip() or parsed_base.netloc
            rewrite_origin_from = f"{parsed_base.scheme}://{parsed_base.netloc}"
            scheme = scope.get("scheme")
            if scheme is None:
                raise RuntimeError("ASGI websocket scope missing scheme")
            rewrite_origin_to = _public_origin_from_host(scheme, client_host)
        else:
            if _is_process_local_shared_path(path):
                return await self.app(scope, receive, send)
            if target not in _SERVICE_PREFIXES:
                return await self.app(scope, receive, send)
            if target == "realtime":
                raise RuntimeError(
                    "user WebSocket /realtime must not be proxied through Granian; "
                    + "connect Centrifugo on port 8000 (dev) or 19000 (tests)"
                )
            if _is_local_target_for_process(target, self._service_name):
                return await self.app(scope, receive, send)
            url_key = _PREFIX_TO_SERVICE_URL_KEY.get(target, target)
            base = settings.server.get_service_url(url_key).rstrip("/")
        parsed = urlparse(base)
        if not parsed.netloc:
            raise RuntimeError(f"Invalid WebSocket upstream for path {path}: {base!r}")

        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        query_string = scope.get("query_string")
        if query_string is None:
            raise RuntimeError("ASGI websocket scope missing query_string")
        query = query_string.decode("latin-1")
        upstream_url = f"{ws_scheme}://{parsed.netloc}{path}"
        if query:
            upstream_url = f"{upstream_url}?{query}"

        forward_headers: list[tuple[str, str]] = []
        for raw_k, raw_v in headers:
            lk = raw_k.decode("latin-1").lower()
            if lk in _WS_HOP_BY_HOP:
                continue
            forward_headers.append((raw_k.decode("latin-1"), raw_v.decode("latin-1")))

        raw_subprotocols = scope.get("subprotocols")
        subprotocols: list[ws_types.Subprotocol] = []
        if raw_subprotocols is not None:
            subprotocols = [ws_types.Subprotocol(value) for value in raw_subprotocols]

        # Consume the handshake before either peer can close the accepted socket.
        # The first receive must precede both accept and rejection.
        first = await receive()
        if first["type"] == "websocket.disconnect":
            return
        if first["type"] != "websocket.connect":
            raise RuntimeError(f"Expected websocket.connect, got {first['type']}")

        try:
            upstream = await websockets.connect(
                upstream_url,
                additional_headers=forward_headers,
                subprotocols=subprotocols if subprotocols else None,
                open_timeout=10,
                ping_interval=None,
                max_size=None,
            )
        except Exception as exc:
            logger.warning(
                "dev_proxy.ws_upstream_failed",
                upstream_url=upstream_url,
                **{"exception.type": type(exc).__name__, "exception.message": str(exc)},
            )
            upstream_failed_close_message: ASGIWebSocketCloseMessage = {
                "type": "websocket.close",
                "code": 1011,
            }
            await send(upstream_failed_close_message)
            return

        if upstream.subprotocol:
            accept_msg: ASGIWebSocketAcceptMessage = {
                "type": "websocket.accept",
                "subprotocol": upstream.subprotocol,
            }
        else:
            accept_msg = {"type": "websocket.accept"}
        await send(accept_msg)

        async def _client_to_upstream() -> None:
            try:
                while True:
                    msg = await receive()
                    mtype = msg["type"]
                    if mtype == "websocket.disconnect":
                        await upstream.close(code=_upstream_close_code(msg.get("code")))
                        return
                    if mtype != "websocket.receive":
                        raise RuntimeError(f"Expected websocket.receive, got {mtype}")
                    message_bytes = msg.get("bytes")
                    if message_bytes is not None:
                        await upstream.send(message_bytes)
                    else:
                        message_text = msg.get("text")
                        if message_text is not None:
                            await upstream.send(message_text)
            except websockets.ConnectionClosed:
                return

        async def _upstream_to_client() -> None:
            try:
                async for frame in upstream:
                    if isinstance(frame, bytes):
                        bytes_message: ASGIWebSocketSendBytesMessage = {
                            "type": "websocket.send",
                            "bytes": frame,
                        }
                        await send(bytes_message)
                    else:
                        if rewrite_origin_from and rewrite_origin_to:
                            frame = _rewrite_upstream_origin_text(
                                frame,
                                upstream_origin=rewrite_origin_from,
                                public_origin=rewrite_origin_to,
                            )
                        text_message: ASGIWebSocketSendTextMessage = {
                            "type": "websocket.send",
                            "text": frame,
                        }
                        await send(text_message)
            except websockets.ConnectionClosed:
                return

        try:
            async with asyncio.TaskGroup() as group:
                pumps = {group.create_task(_client_to_upstream()), group.create_task(_upstream_to_client())}
                _, pending = await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    _ = task.cancel()
        finally:
            await upstream.close()
            normal_close_message: ASGIWebSocketCloseMessage = {"type": "websocket.close", "code": 1000}
            await send(normal_close_message)
