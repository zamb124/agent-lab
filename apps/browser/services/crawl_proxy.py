"""Choose Chromium's route before creating a crawl context. Never replace a live page."""

import asyncio
from time import monotonic
from typing import final
from urllib.parse import urlsplit

from playwright.async_api import Error, ProxySettings
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from apps.browser.models.types import BrowserHandle
from core.http.proxy_pool import ProxyEndpoint, ProxyPool
from core.logging import get_logger
from core.utils.domain import local_base_domain

logger = get_logger(__name__)

_LOCAL: tuple[str, ...] = (
    "<local>", "localhost", "*.localhost", "*.local", "*.internal", "*.test", "*.invalid",
    "lvh.me", "*.lvh.me", "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "169.254.0.0/16", "100.64.0.0/10", "[::1]", "fc00::/7", "fe80::/10",
)
_CONNECTION_ERRORS = frozenset({
    "net::ERR_PROXY_CONNECTION_FAILED", "net::ERR_TUNNEL_CONNECTION_FAILED",
    "net::ERR_CONNECTION_TIMED_OUT", "net::ERR_TIMED_OUT", "net::ERR_CONNECTION_RESET",
    "net::ERR_CONNECTION_CLOSED", "net::ERR_ADDRESS_UNREACHABLE", "net::ERR_NETWORK_CHANGED",
})


def proxy_settings(route: ProxyEndpoint, no_proxy: str | None = None) -> ProxySettings:
    proxy: ProxySettings = {"server": route.server, "bypass": "<-loopback>"}
    if no_proxy is not None:
        # Only the test-stack connectivity probe can use local fixture bypasses.
        bypass = dict.fromkeys(_LOCAL)
        for raw in no_proxy.split(","):
            item = raw.strip()
            if item and item not in {"::1", "<-loopback>"}:
                bypass["*" + item if item.startswith(".") else item] = None
        proxy["bypass"] = ",".join(bypass)
    if route.username is not None and route.password is not None:
        proxy["username"] = route.username
        proxy["password"] = route.password
    return proxy


def connection_failed(error: Error) -> bool:
    # Only the probe navigation is eligible, never a selector or an action timeout.
    message = error.message.removeprefix("Page.goto: ")
    return isinstance(error, PlaywrightTimeoutError) or message.partition(" ")[0] in _CONNECTION_ERRORS


async def _probe_failed(browser: BrowserHandle, url: str, proxy: ProxySettings | None = None) -> bool:
    context = await browser.new_context(proxy=proxy)
    try:
        page = await context.new_page()
        try:
            # Headers alone can arrive over a stalled route. Require the static
            # document to finish, without waiting for images or network idle.
            async with asyncio.timeout(4):
                response = await page.goto(url, wait_until="commit")
                if response is not None and response.ok and response.request.redirected_from is None:
                    _ = await response.finished()
                    await page.wait_for_load_state("domcontentloaded")
        except TimeoutError:
            return True
        except Error as error:
            return connection_failed(error)
        return False
    finally:
        await context.close()


@final
class CrawlProxy:
    """One direct connectivity check per CDP connection, outside the lease and factory locks."""

    def __init__(self, probe_url: str, proxies: dict[str, ProxySettings]) -> None:
        self._url = probe_url
        self._proxies = proxies
        self._pool = ProxyPool()
        self._routes: dict[str, tuple[BrowserHandle, float, ProxySettings | None]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def _probe(self, browser: BrowserHandle, endpoint: str) -> ProxySettings | None:
        if not await _probe_failed(browser, self._url):
            return None
        if len(self._proxies) == 1:
            return next(iter(self._proxies.values()))
        for key in self._pool.routes(endpoint, list(self._proxies), len(self._proxies)):
            started = monotonic()
            failed = await _probe_failed(browser, self._url, self._proxies[key])
            self._pool.record(endpoint, key, None if failed else monotonic() - started)
            if not failed:
                return self._proxies[key]
        raise RuntimeError("Browser test probe failed directly and through the configured pool")

    async def select(
        self, browser: BrowserHandle, endpoint: str, *, initial_url: str | None = None,
    ) -> ProxySettings | None:
        # A local navigation must neither wait on an external probe nor change its cached route.
        if initial_url and local_base_domain(urlsplit(initial_url).hostname or "") is not None:
            return None
        async with self._locks.setdefault(endpoint, asyncio.Lock()):
            route = self._routes.get(endpoint)
            if route is None or route[0] is not browser or monotonic() >= route[1]:
                proxy = await self._probe(browser, endpoint)
                self._routes[endpoint] = route = (browser, monotonic() + 60, proxy)
                logger.info("browser.crawl.route", endpoint=endpoint, via_proxy=proxy is not None)
            return route[2]
