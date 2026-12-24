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

from core.config import BaseSettings, get_settings
from core.http.egress_route_preference import (
    egress_prefer_proxy_delete,
    egress_prefer_proxy_get,
    egress_prefer_proxy_set,
)
from core.http.proxy_pool import ConnectionTrace, configured_routes, proxy_pool
from core.logging import get_logger
from core.types import JsonValue, require_json_value
from core.utils.domain import local_base_domain
from core.utils.http_origin import normalized_http_origin

logger = get_logger(__name__)


def http_header_text(headers: httpx2.Headers, name: str) -> str | None:
    """Строковое значение заголовка. ``Headers.get`` в stub httpx2 возвращает Any."""
    value = cast(object, headers.get(name))
    if isinstance(value, str):
        return value
    return None

_CONNECT_RETRY_EXCEPTIONS = (httpx2.ConnectError, httpx2.ConnectTimeout)

# Базовый набор статусов для SMART (401 добавляется через settings.proxy.retry_http_401_via_proxy).
HTTP_STATUS_RETRY_VIA_PROXY = frozenset({403, 429, 451})

# Google Generative Language и аналоги: direct из RU часто даёт 400 FAILED_PRECONDITION
# ("User location is not supported"), при этом сеть успешна — DIRECT_FIRST не уходит в proxy.
_GEO_BLOCK_BODY_MARKERS: frozenset[str] = frozenset(
    {
        "user location is not supported",
        "failed_precondition",
    }
)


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


async def _send_request(
    client: httpx2.AsyncClient,
    method: str,
    url: str,
    kwargs: HttpRequestKwargs,
    *,
    timeout: float | None = None,
) -> httpx2.Response:
    request_kwargs = _normalized_request_kwargs(kwargs)
    if timeout is None:
        return await client.request(method, url, **request_kwargs)
    return await client.request(method, url, timeout=timeout, **request_kwargs)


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


def _retry_http_statuses_for_smart() -> frozenset[int]:
    s = set(HTTP_STATUS_RETRY_VIA_PROXY)
    if get_settings().proxy.retry_http_401_via_proxy:
        s.add(401)
    return frozenset(s)


def _response_indicates_geo_block(response: httpx2.Response) -> bool:
    """Узкий маркер geo-block (не любой HTTP 400). Тело уже должно быть прочитано."""
    if response.status_code != 400:
        return False
    body = response.text.lower()
    return any(marker in body for marker in _GEO_BLOCK_BODY_MARKERS)


def _replayable(method: str, kwargs: HttpRequestKwargs) -> bool:
    return method in {"GET", "HEAD", "OPTIONS"} and not any(
        key in kwargs for key in ("content", "data", "json", "files")
    )


async def _should_retry_http_via_proxy(response: httpx2.Response) -> bool:
    if response.status_code in _retry_http_statuses_for_smart():
        return True
    if response.status_code != 400:
        return False
    # stream=True не буферизует тело: .text без aread() даёт ResponseNotRead.
    _ = await response.aread()
    return _response_indicates_geo_block(response)


async def _request_direct_burst(
    method: str,
    url: str,
    *,
    timeout: float,
    attempts: int,
    httpx_client_kwargs: HttpClientKwargs | None = None,
    **kwargs: Unpack[HttpRequestKwargs],
) -> httpx2.Response:
    http_method = method.upper()
    last: BaseException | None = None
    hck = httpx_client_kwargs or {}
    for attempt in range(attempts):
        async with get_httpx_client(
            timeout=timeout, strategy=ProxyStrategy.DIRECT_ONLY, **hck
        ) as client:
            try:
                return await client.request(http_method, url, **kwargs)
            except _CONNECT_RETRY_EXCEPTIONS as e:
                last = e
                logger.warning(
                    "http.event",
                    __name__=type(e).__name__,
                    attempt=attempt + 1,
                    attempts=attempts,
                )
    if last is None:
        raise RuntimeError("request_public_oauth: attempts must be >= 1")
    raise last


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
    hck = httpx_client_kwargs or {}
    try:
        return await _request_direct_burst(
            method,
            url,
            timeout=timeout,
            attempts=direct_attempts_before_proxy,
            httpx_client_kwargs=hck,
            **kwargs,
        )
    except _CONNECT_RETRY_EXCEPTIONS as exc:
        logger.warning(
            "http.direct_burst.exhausted",
            exception_type=type(exc).__name__,
        )

    if _platform_proxy_active():
        try:
            async with get_httpx_client(
                timeout=timeout, strategy=ProxyStrategy.PROXY_ONLY, **hck
            ) as client:
                return await client.request(method.upper(), url, **kwargs)
        except _CONNECT_RETRY_EXCEPTIONS as e:
            logger.warning("http.event", exception_type=type(e).__name__)

    return await _request_direct_burst(
        method,
        url,
        timeout=timeout,
        attempts=direct_attempts_after_proxy,
        httpx_client_kwargs=hck,
        **kwargs,
    )


def _local_route(url: str, strategy: ProxyStrategy) -> bool:
    try:
        host = (urlparse(url).hostname or "").rstrip(".")
    except ValueError as exc:
        raise httpx2.InvalidURL("Invalid request host") from exc
    # In-process transports may use a relative path. It has no external origin.
    if not host and (strategy == ProxyStrategy.PROXY_ONLY or not url.startswith("/")):
        raise httpx2.InvalidURL("An absolute destination is required")
    local = (
        ("." not in host and ":" not in host)
        or host.endswith((".internal", ".local", ".svc"))
        or ".svc." in host
        or local_base_domain(host) is not None
    )
    if local and strategy == ProxyStrategy.PROXY_ONLY:
        raise httpx2.ConnectError("Proxy-only strategy cannot reach an internal destination")
    return local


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
        self._clients: dict[str | None, httpx2.AsyncClient] | None = {} if keepalive else None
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

    def _create_client(self, proxy_url: str | None = None) -> httpx2.AsyncClient:
        if proxy_url is not None:
            settings = self._get_settings()
            connect_timeout = settings.proxy.connect_timeout
        else:
            connect_timeout = float(self.timeout)

        kwargs = self.kwargs

        return httpx2.AsyncClient(
            timeout=httpx2.Timeout(self.timeout, connect=connect_timeout),
            proxy=proxy_url,
            trust_env=False,
            **kwargs,
        )

    def _buffered_client(self, proxy: str | None) -> AbstractAsyncContextManager[httpx2.AsyncClient]:
        if self._clients is None:
            return self._create_client(proxy)
        # One session per route. Buffered callers share it until the owner closes it.
        if proxy not in self._clients:
            self._clients[proxy] = self._create_client(proxy)
        return nullcontext(self._clients[proxy])

    def _route_errors(self, method: str, kwargs: HttpRequestKwargs) -> tuple[type[httpx2.TransportError], ...]:
        # A read timeout can occur after transmission. Only a safe, bodyless
        # SMART request may switch routes before a response reaches its caller.
        if self._strategy == ProxyStrategy.SMART and _replayable(method, kwargs):
            return (*_CONNECT_RETRY_EXCEPTIONS, httpx2.ReadTimeout)
        return _CONNECT_RETRY_EXCEPTIONS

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
        proxy: str | None = None,
    ) -> httpx2.Response:
        trace = ConnectionTrace(kwargs.get("extensions"))
        options: HttpRequestKwargs = {**kwargs, "extensions": {**(kwargs.get("extensions") or {}), "trace": trace}}
        try:
            if stream is not None:
                response = await stream.open_response(self._create_client(proxy), options)
            else:
                async with self._buffered_client(proxy) as client:
                    response = await _send_request(client, method, url, options)
        except (httpx2.ConnectTimeout, httpx2.ConnectError, httpx2.ProxyError) as exc:
            if trace.sent:
                # A redirect or callback failed after transmission. Do not replay the body.
                raise httpx2.ReadError("Connection failed after request transmission") from exc
            raise
        if proxy is not None and trace.seconds is not None and response.status_code != 407:
            proxy_pool.record(normalized_http_origin(self.absolute_request_url(url)), proxy, trace.seconds)
        return response

    async def _request_via_proxy_rotation(
        self,
        method: str,
        url: str,
        kwargs: HttpRequestKwargs,
        stream: "_StreamContextManager | None",
        origin: str,
    ) -> httpx2.Response:
        config = self._get_settings().proxy
        urls = configured_routes(config.proxies) if config.enabled else []
        routes = proxy_pool.routes(origin, urls, self._proxy_attempts)
        if not routes:
            raise httpx2.ConnectError("Proxy requested but not configured")
        for index, proxy in enumerate(routes):
            try:
                response = await self._attempt(method, url, kwargs, stream, proxy)
            except (*self._route_errors(method, kwargs), httpx2.ProxyError) as exc:
                proxy_pool.record(origin, proxy, None)
                logger.warning("http.proxy.route_failed", attempt=index + 1, exception_type=type(exc).__name__)
                if index + 1 == len(routes):
                    if isinstance(exc, httpx2.ProxyError):
                        raise httpx2.ConnectError("Proxy tunnel unavailable") from exc
                    raise
                continue
            if response.status_code == 407:
                proxy_pool.record(origin, proxy, None)
                if index + 1 < len(routes) and _replayable(method, kwargs):
                    await _discard_response(response, stream)
                    continue
            return response
        raise RuntimeError("proxy rotation exited without response")

    async def route_request(
        self,
        method: str,
        url: str,
        kwargs: HttpRequestKwargs,
        stream: "_StreamContextManager | None",
    ) -> httpx2.Response:
        strategy = self._strategy
        absolute = self.absolute_request_url(url) if self.kwargs.get("base_url") else url

        local = _local_route(absolute, strategy)

        async def direct() -> httpx2.Response:
            attempts = self.LOCAL_CONNECT_ATTEMPTS if local else self._direct_attempts
            for attempt in range(attempts):
                try:
                    return await self._attempt(method, url, kwargs, stream)
                except _CONNECT_RETRY_EXCEPTIONS:
                    if attempt + 1 == attempts:
                        raise
                    if local:
                        await asyncio.sleep(self.LOCAL_CONNECT_RETRY_DELAY_SEC)
            raise RuntimeError("connection budget must be positive")

        if local or strategy == ProxyStrategy.DIRECT_ONLY:
            return await direct()
        origin = normalized_http_origin(absolute)

        async def via_proxy() -> httpx2.Response:
            return await self._request_via_proxy_rotation(method, url, kwargs, stream, origin)

        if strategy == ProxyStrategy.PROXY_ONLY:
            return await via_proxy()
        if strategy == ProxyStrategy.PROXY_FIRST:
            try:
                return await via_proxy()
            except _CONNECT_RETRY_EXCEPTIONS:
                return await direct()

        if not _platform_proxy_active():
            return await direct()
        if self._remember_route and await egress_prefer_proxy_get(origin):
            try:
                response = await via_proxy()
            except self._route_errors(method, kwargs):
                await egress_prefer_proxy_delete(origin)
                return await direct()
            if response.is_success:
                await egress_prefer_proxy_set(origin)
                return response
            await egress_prefer_proxy_delete(origin)
            if not _replayable(method, kwargs):
                return response
            await _discard_response(response, stream)
            return await direct()

        try:
            response = await direct()
        except self._route_errors(method, kwargs):
            try:
                response = await via_proxy()
            except _CONNECT_RETRY_EXCEPTIONS:
                if strategy != ProxyStrategy.DIRECT_FIRST:
                    raise
                if self._remember_route:
                    await egress_prefer_proxy_delete(origin)
                return await direct()
        else:
            if (
                strategy != ProxyStrategy.SMART
                or not _replayable(method, kwargs)
                or not await _should_retry_http_via_proxy(response)
            ):
                return response
            await _discard_response(response, stream)
            response = await via_proxy()
        if self._remember_route and response.is_success:
            await egress_prefer_proxy_set(origin)
        return response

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
