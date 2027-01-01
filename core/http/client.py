"""
HTTP клиент с поддержкой прокси и автоматической ротацией при ошибках.

Использование:
    async with get_httpx_client(strategy=ProxyStrategy.DIRECT_FIRST) as client:
        response = await client.post("https://api.example.com", json={...})
"""

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from enum import Enum
from ssl import SSLContext
from types import TracebackType
from typing import ClassVar, TypedDict, Unpack, cast
from urllib.parse import urljoin, urlparse

import httpx2
from httpx2._transports.base import AsyncBaseTransport
from httpx2._types import (
    AuthTypes,
    CertTypes,
    CookieTypes,
    HeaderTypes,
    QueryParamTypes,
    RequestContent,
    RequestData,
    RequestExtensions,
    RequestFiles,
)
from linnex_native import RoutePlan, normalized_http_origin

from core.config import BaseSettings, get_settings
from core.http.egress_route_preference import (
    egress_prefer_proxy_delete,
    egress_prefer_proxy_get,
    egress_prefer_proxy_set,
)
from core.http.native_transport import NativeTransport
from core.http.proxy_pool import ConnectionTrace, configured_routes, proxy_pool
from core.logging import get_logger
from core.types import JsonValue, require_json_value
from core.utils.domain import local_base_domain

logger = get_logger(__name__)


def http_header_text(headers: httpx2.Headers, name: str) -> str | None:
    """Строковое значение заголовка. ``Headers.get`` в stub httpx2 возвращает Any."""
    value = cast(object, headers.get(name))
    if isinstance(value, str):
        return value
    return None

class HttpRequestKwargs(TypedDict, total=False):
    content: RequestContent | None
    data: RequestData | None
    files: RequestFiles | None
    json: JsonValue | None
    params: QueryParamTypes | None
    headers: HeaderTypes | None
    cookies: CookieTypes | None
    auth: AuthTypes | None
    follow_redirects: bool
    extensions: RequestExtensions | None


class HttpClientKwargs(TypedDict, total=False):
    auth: AuthTypes | None
    params: QueryParamTypes | None
    headers: HeaderTypes | None
    cookies: CookieTypes | None
    verify: SSLContext | str | bool
    cert: CertTypes | None
    http1: bool
    http2: bool
    mounts: Mapping[str, AsyncBaseTransport | None] | None
    follow_redirects: bool
    limits: httpx2.Limits
    max_redirects: int
    event_hooks: Mapping[str, list[Callable[..., object]]] | None
    base_url: httpx2.URL | str
    transport: AsyncBaseTransport | None
    default_encoding: str | Callable[[bytes], str]


def _normalized_request_kwargs(kwargs: HttpRequestKwargs) -> HttpRequestKwargs:
    if "json" not in kwargs or kwargs["json"] is None:
        return kwargs
    return {**kwargs, "json": require_json_value(kwargs["json"], "http request json")}


PUBLIC_OAUTH_DIRECT_ATTEMPTS_BEFORE_PROXY = 3
PUBLIC_OAUTH_DIRECT_ATTEMPTS_AFTER_PROXY = 2


class ProxyStrategy(Enum):
    """Стратегия использования прокси для HTTP запросов."""

    DIRECT_FIRST = "direct_first"  # Сначала прямое подключение, затем прокси
    PROXY_FIRST = "proxy_first"  # Сначала прокси, затем прямое подключение
    DIRECT_ONLY = "direct_only"  # Только прямое подключение
    PROXY_ONLY = "proxy_only"  # Только через прокси
    SMART = (
        "smart"  # Сначала напрямую; при триггерных статусах — через platform proxy; learn в Redis
    )


def _require_proxy_strategy(strategy: ProxyStrategy | str) -> ProxyStrategy:
    if isinstance(strategy, ProxyStrategy):
        return strategy
    try:
        return ProxyStrategy(strategy)
    except ValueError as exc:
        raise ValueError(f"Unknown strategy: {strategy}") from exc


def _platform_proxy_active() -> bool:
    p = get_settings().proxy
    return bool(p.enabled and p.proxies)


async def request_public_oauth(
    method: str,
    url: str,
    *,
    timeout: float = 30.0,
    direct_attempts_before_proxy: int = PUBLIC_OAUTH_DIRECT_ATTEMPTS_BEFORE_PROXY,
    direct_attempts_after_proxy: int = PUBLIC_OAUTH_DIRECT_ATTEMPTS_AFTER_PROXY,
    httpx_client_kwargs: HttpClientKwargs | None = None,
    **kwargs: Unpack[HttpRequestKwargs],
) -> httpx2.Response:
    """
    Исходящие запросы к публичным OAuth/identity API: несколько попыток без прокси,
    затем через platform proxy (если proxy.enabled и список proxies непустой),
    затем снова несколько попыток без прокси.
    """
    async with get_httpx_client(
        timeout=timeout, direct_attempts=direct_attempts_before_proxy, remember_route=False,
        **(httpx_client_kwargs or {}),
    ) as client:
        return await client.route_request(
            method.upper(), url, kwargs, None, oauth_final_attempts=direct_attempts_after_proxy,
        )


def _route_origin(url: str) -> str | None:
    try:
        # Classify the same canonical host that the connector will actually dial.
        origin = normalized_http_origin(url)
        host = urlparse(origin).hostname or ""
    except ValueError as exc:
        raise httpx2.InvalidURL("Invalid request host") from exc
    if (
        ("." not in host and ":" not in host)
        or host.endswith((".internal", ".local", ".svc"))
        or ".svc." in host
        or local_base_domain(host) is not None
    ):
        return None
    return origin


async def _guard_proxy_destination(request: httpx2.Request) -> None:
    # HTTPX issues redirects and auth follow-ups inside the original attempt.
    if _route_origin(str(request.url)) is None:
        raise httpx2.InvalidURL("Cannot forward an internal destination through a proxy")


async def request_with_strategy(
    method: str,
    url: str,
    *,
    strategy: ProxyStrategy | str = ProxyStrategy.DIRECT_FIRST,
    proxy_attempts: int = 3,
    direct_attempts: int = 2,
    timeout: float = 30.0,
    **kwargs: Unpack[HttpRequestKwargs],
) -> httpx2.Response:
    """Run a single request through the same routing policy as the streaming client."""
    async with get_httpx_client(
        timeout=timeout, strategy=strategy, proxy_attempts=proxy_attempts, direct_attempts=direct_attempts
    ) as client:
        return await client.request(method, url, **kwargs)


class SmartProxyClient:
    """
    HTTP клиент с автоматической ротацией прокси при таймаутах.

    При ConnectTimeout автоматически пробует следующий прокси.
    """

    # Loopback под параллельной нагрузкой теряет SYN (accept-очередь granian
    # и проброс портов Docker Desktop на macOS): connect, не дошедший до
    # сервера, безопасно повторить — запрос не был отправлен.
    LOCAL_CONNECT_ATTEMPTS: ClassVar[int] = 4
    LOCAL_CONNECT_RETRY_DELAY_SEC: ClassVar[float] = 0.15

    def __init__(
        self,
        timeout: float = 30.0,
        *,
        strategy: ProxyStrategy = ProxyStrategy.DIRECT_FIRST,
        proxy_attempts: int = 3,
        direct_attempts: int = 1,
        keepalive: bool = False,
        remember_route: bool = True,
        **kwargs: Unpack[HttpClientKwargs],
    ) -> None:
        self.timeout: float = timeout
        self.kwargs: HttpClientKwargs = kwargs
        self._streams: set[_StreamContextManager] = set()
        self._settings: BaseSettings | None = None
        self._remember_route: bool = remember_route
        self._clients: dict[tuple[str | None, bool], httpx2.AsyncClient] | None = {} if keepalive else None
        self._strategy: ProxyStrategy = strategy
        if direct_attempts < 1:
            raise ValueError("direct_attempts must be positive")
        if proxy_attempts < 1:
            raise ValueError("proxy_attempts must be positive")
        self._proxy_attempts: int = proxy_attempts
        self._direct_attempts: int = direct_attempts

    async def __aenter__(self) -> "SmartProxyClient":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        for stream in tuple(self._streams):
            await stream.close_response()
        if self._clients:
            clients = tuple(self._clients.values())
            self._clients.clear()
            _ = await asyncio.gather(*(client.aclose() for client in clients))

    def _get_settings(self) -> BaseSettings:
        if self._settings is None:
            self._settings = get_settings()
        return self._settings

    def _create_client(self, proxy_url: str | None, wire_trace: bool) -> httpx2.AsyncClient:
        kwargs = self.kwargs.copy()
        if proxy_url is not None:
            settings = self._get_settings()
            connect_timeout = settings.proxy.connect_timeout
            hooks = kwargs.get("event_hooks") or {}
            kwargs["event_hooks"] = {**hooks, "request": [*hooks.get("request", []), _guard_proxy_destination]}
        else:
            connect_timeout = float(self.timeout)

        # Caller-owned TLS contexts (including bank certificates), custom mounts and
        # protocol settings must be honoured by the backend that created them.
        custom = wire_trace or any(key in kwargs for key in ("verify", "cert", "http1", "http2", "limits", "mounts"))
        if not custom and (proxy_url is not None or kwargs.get("transport") is None):
            kwargs["transport"] = NativeTransport(proxy_url, connect_timeout, self.timeout)
            proxy_url = None
        return httpx2.AsyncClient(
            timeout=httpx2.Timeout(self.timeout, connect=connect_timeout),
            proxy=proxy_url, trust_env=False, **kwargs,
        )

    def _buffered_client(self, proxy: str | None, wire_trace: bool) -> AbstractAsyncContextManager[httpx2.AsyncClient]:
        key = (proxy, wire_trace)
        if self._clients is None:
            return self._create_client(*key)
        if key not in self._clients:
            self._clients[key] = self._create_client(*key)
        return nullcontext(self._clients[key])

    def absolute_request_url(self, url: str) -> str:
        if url.startswith("http://") or url.startswith("https://"):
            return url
        base = self.kwargs.get("base_url")
        if base is None:
            raise ValueError(
                'SmartProxyClient: relative URL requires base_url in client kwargs '
                + '(egress preference by origin).'
            )
        return urljoin(str(base), url)

    async def _attempt(
        self,
        method: str,
        url: str,
        kwargs: HttpRequestKwargs,
        stream: "_StreamContextManager | None",
        origin: str,
        proxy: str | None,
    ) -> httpx2.Response:
        extensions = kwargs.get("extensions") or {}
        wire_trace = extensions.get("trace") is not None
        trace = ConnectionTrace(extensions)
        options: HttpRequestKwargs = {**kwargs, "extensions": {**extensions, "trace": trace}}
        try:
            if stream is not None:
                response = await stream.open_response(self._create_client(proxy, wire_trace), options)
            else:
                async with self._buffered_client(proxy, wire_trace) as client:
                    response = await client.request(method, url, **_normalized_request_kwargs(options))
        except (httpx2.ConnectTimeout, httpx2.ConnectError, httpx2.ProxyError) as exc:
            if trace.sent:
                # A redirect or callback failed after transmission. Do not replay the body.
                raise httpx2.ReadError("Connection failed after request transmission") from exc
            raise
        if proxy is not None and trace.seconds is not None and response.status_code != 407:
            proxy_pool.record(origin, proxy, trace.seconds)
        return response

    def _ranked_proxies(self, origin: str) -> list[str]:
        config = self._get_settings().proxy
        urls = configured_routes(config.proxies) if config.enabled else []
        return proxy_pool.routes(origin, urls, self._proxy_attempts)

    async def route_request(
        self,
        method: str,
        url: str,
        kwargs: HttpRequestKwargs,
        stream: "_StreamContextManager | None",
        *,
        oauth_final_attempts: int | None = None,
    ) -> httpx2.Response:
        absolute = self.absolute_request_url(url) if self.kwargs.get("base_url") else url
        # Relative paths are valid for in-process transports only.
        relative = absolute.startswith("/") and not absolute.startswith("//")
        destination = None if relative and self._strategy != ProxyStrategy.PROXY_ONLY else _route_origin(absolute)
        local = destination is None
        if local and self._strategy == ProxyStrategy.PROXY_ONLY:
            raise httpx2.ConnectError("Proxy-only strategy cannot reach an internal destination")
        strategy = ProxyStrategy.DIRECT_ONLY if local else self._strategy
        enabled = strategy != ProxyStrategy.DIRECT_ONLY and _platform_proxy_active()
        origin = destination or ""
        plan = RoutePlan(
            strategy.value, method, any(key in kwargs for key in ("content", "data", "json", "files")),
            self.LOCAL_CONNECT_ATTEMPTS if local else self._direct_attempts,
            enabled, self._remember_route,
            strategy == ProxyStrategy.SMART and bool(self._get_settings().proxy.retry_http_401_via_proxy),
            None if local else oauth_final_attempts,
        )
        if plan.learns and await egress_prefer_proxy_get(origin):
            plan.prefer_proxy()

        routes: list[str] = []
        while True:
            index = plan.proxy_index
            if index == 0:
                routes = self._ranked_proxies(origin)
            more = index is not None and index + 1 < len(routes)
            proxy = routes[index] if index is not None and routes else None
            try:
                if index is not None and proxy is None:
                    raise httpx2.ConnectError("Proxy requested but not configured")
                response = await self._attempt(method, url, kwargs, stream, origin, proxy)
            except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.ProxyError, httpx2.ReadTimeout) as exc:
                retry, remember = plan.failure(isinstance(exc, httpx2.ReadTimeout), more)
                if proxy is not None and not isinstance(exc, httpx2.ReadTimeout):
                    proxy_pool.record(origin, proxy, None)
                    logger.warning("http.proxy.route_failed", exception_type=type(exc).__name__)
                if remember is False:
                    await egress_prefer_proxy_delete(origin)
                if not retry:
                    if isinstance(exc, httpx2.ProxyError):
                        raise httpx2.ConnectError("Proxy tunnel unavailable") from exc
                    raise
                if local:
                    await asyncio.sleep(self.LOCAL_CONNECT_RETRY_DELAY_SEC)
                continue

            if proxy is not None and response.status_code == 407:
                proxy_pool.record(origin, proxy, None)
            text = ""
            if plan.inspect_body(response.status_code):
                _ = await response.aread()
                text = response.text
            retry, remember = plan.response(response.status_code, text, more)
            if remember is True:
                await egress_prefer_proxy_set(origin)
            elif remember is False:
                await egress_prefer_proxy_delete(origin)
            if not retry:
                return response
            await _discard_response(response, stream)

    async def get(self, url: str, **kwargs: Unpack[HttpRequestKwargs]) -> httpx2.Response:
        return await self.request("get", url, **kwargs)

    async def post(self, url: str, **kwargs: Unpack[HttpRequestKwargs]) -> httpx2.Response:
        return await self.request("post", url, **kwargs)

    async def put(self, url: str, **kwargs: Unpack[HttpRequestKwargs]) -> httpx2.Response:
        return await self.request("put", url, **kwargs)

    async def delete(self, url: str, **kwargs: Unpack[HttpRequestKwargs]) -> httpx2.Response:
        return await self.request("delete", url, **kwargs)

    async def patch(self, url: str, **kwargs: Unpack[HttpRequestKwargs]) -> httpx2.Response:
        return await self.request("patch", url, **kwargs)

    async def request(
        self,
        method: str,
        url: str,
        **kwargs: Unpack[HttpRequestKwargs],
    ) -> httpx2.Response:
        return await self.route_request(method.upper(), url, kwargs, None)

    def stream(
        self,
        method: str,
        url: str,
        **kwargs: Unpack[HttpRequestKwargs],
    ) -> "_StreamContextManager":
        return _StreamContextManager(self, self._streams, method, url, **kwargs)


class _StreamContextManager:
    """Менеджер контекста для streaming-запросов с retry прокси"""

    def __init__(
        self,
        smart_client: SmartProxyClient,
        active: set["_StreamContextManager"],
        method: str,
        url: str,
        **kwargs: Unpack[HttpRequestKwargs],
    ) -> None:
        self._active: set[_StreamContextManager] = active
        self._smart_client: SmartProxyClient = smart_client
        self._method: str = method
        self._url: str = url
        self._kwargs: HttpRequestKwargs = kwargs
        self._client: httpx2.AsyncClient | None = None
        self._stream_cm: AbstractAsyncContextManager[httpx2.Response] | None = None

    async def open_response(
        self, client: httpx2.AsyncClient, options: HttpRequestKwargs
    ) -> httpx2.Response:
        self._client = client
        try:
            context = client.stream(self._method, self._url, **_normalized_request_kwargs(options))
            response = await context.__aenter__()
            self._stream_cm = context
            self._active.add(self)
            return response
        except BaseException:
            await self.close_response()
            raise

    async def close_response(self) -> None:
        await self.__aexit__(None, None, None)

    async def __aenter__(self) -> httpx2.Response:
        try:
            return await self._smart_client.route_request(self._method.upper(), self._url, self._kwargs, self)
        except BaseException:
            await self.close_response()
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self._active.discard(self)
        context, self._stream_cm = self._stream_cm, None
        client, self._client = self._client, None
        try:
            if context is not None:
                _ = await context.__aexit__(exc_type, exc_val, exc_tb)
        finally:
            if client is not None:
                await client.aclose()


async def _discard_response(response: httpx2.Response, stream: _StreamContextManager | None) -> None:
    if stream is not None:
        await stream.close_response()
    else:
        await response.aclose()


@asynccontextmanager
async def public_download_client(timeout_seconds: float) -> AsyncGenerator[SmartProxyClient]:
    """Try direct access first. Redirects and proxy attempts share the download deadline."""
    idle = min(timeout_seconds, get_settings().proxy.connect_timeout) if _platform_proxy_active() else timeout_seconds
    async with (
        asyncio.timeout(timeout_seconds),
        get_httpx_client(timeout=idle, strategy=ProxyStrategy.SMART, follow_redirects=True, remember_route=False) as client,
    ):
        yield client


def get_httpx_client(
    timeout: float = 30.0,
    strategy: ProxyStrategy | str = ProxyStrategy.DIRECT_FIRST,
    proxy_attempts: int = 3,
    direct_attempts: int = 1,
    *,
    keepalive: bool = False,
    remember_route: bool = True,
    **kwargs: Unpack[HttpClientKwargs],
) -> SmartProxyClient:
    """
    Создает HTTP клиент с настраиваемой стратегией прокси.

    Аргументы:
        timeout: Таймаут запросов
        strategy: Стратегия (direct_first, proxy_first, direct_only, proxy_only, smart)
        proxy_attempts: Количество попыток через прокси (для proxy_first)
        direct_attempts: Количество попыток прямого подключения (для direct_first)
        keepalive: Переиспользовать соединения и cookies внутри одного владельца до aclose.
        remember_route: Читать и записывать предпочтение маршрута в Redis.
        **kwargs: Дополнительные параметры для httpx2.AsyncClient

    Возвращает:
        SmartProxyClient с настроенной стратегией
    """
    raw_kwargs = cast(Mapping[str, object], kwargs)
    if "proxy" in raw_kwargs:
        raise ValueError(
            "get_httpx_client: unsupported keyword 'proxy'; "
            + "use strategy=ProxyStrategy.PROXY_ONLY, DIRECT_ONLY, etc."
        )
    strategy = _require_proxy_strategy(strategy)
    return SmartProxyClient(
        timeout=timeout,
        strategy=strategy,
        proxy_attempts=proxy_attempts,
        direct_attempts=direct_attempts,
        keepalive=keepalive,
        remember_route=remember_route,
        **kwargs,
    )
