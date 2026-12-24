"""Chromium may change transport only after a direct connection failure."""

import asyncio

import pytest
from aiohttp import web
from playwright.async_api import Error
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import SecretStr

from apps.browser.config import BrowserSettings, crawl_proxy
from apps.browser.services.crawl_proxy import CrawlProxy, connection_failed, proxy_settings
from core.config import ProxyConfig
from core.http.proxy_pool import approved_proxies
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.chromium import Browsers


@pytest.mark.parametrize(("error", "retry"), [
    (PlaywrightTimeoutError("Timeout exceeded"), True),
    (Error("Page.goto: net::ERR_CONNECTION_RESET at https://example.com/"), True),
    (Error("net::ERR_ADDRESS_UNREACHABLE"), True),
    (Error("net::ERR_CERT_AUTHORITY_INVALID"), False),
    (Error("net::ERR_BLOCKED_BY_CLIENT"), False),
    (Error("net::ERR_NAME_NOT_RESOLVED"), False),
    (Error("Target closed"), False),
    (Error("HTTP 403\nnet::ERR_TIMED_OUT"), False),
    (Error("HTTP 429"), False),
])
def test_commit_error_policy(error: Error, retry: bool) -> None:
    assert connection_failed(error) is retry


def test_chromium_keeps_local_routes_direct_and_credentials_out_of_server() -> None:
    route, = approved_proxies(["http://a%40b:p%23ss@proxy.test:8080"], allow_http_connect=True).values()
    config = proxy_settings(route, ".corp.test,::1,<-loopback>")
    assert config.get("server") == "http://proxy.test:8080"
    assert config.get("username") == "a@b"
    assert config.get("password") == "p#ss"
    raw = config.get("bypass")
    assert raw is not None
    bypass = raw.split(",")
    assert {"<local>", "*.internal", "localhost", "*.lvh.me", "127.0.0.0/8", "[::1]", "*.corp.test"} <= set(bypass)
    assert "<-loopback>" not in bypass


def test_browser_proxy_requires_test_environment() -> None:
    proxy = "http://user:private-value@proxy.test:8080"
    settings = BrowserSettings(testing=False, https_proxy=SecretStr(proxy))
    settings.browser.crawl_probe_url = "https://example.com/"
    assert crawl_proxy(settings) is None
    assert "private-value" not in repr(settings)
    assert "https_proxy" not in settings.model_dump()
    assert crawl_proxy(settings.model_copy(update={"testing": True})) is not None


def test_project_pool_without_shell_proxy() -> None:
    settings = BrowserSettings(
        testing=True, https_proxy=None,
        proxy=ProxyConfig(enabled=True, proxies=["https://first.test", "https://second.test"]),
    )
    settings.browser.crawl_probe_url = "https://example.com/"
    settings.browser.crawl_pool_enabled = False
    assert crawl_proxy(settings) is not None
    settings.proxy.enabled = False
    assert crawl_proxy(settings) is None
    settings.proxy.enabled = True
    settings.proxy.browser = "blocked"
    assert crawl_proxy(settings) is None


@pytest.mark.parametrize("status", [200, 403, 429, 503])
async def test_http_response_keeps_route_direct(browsers: Browsers, status: int) -> None:
    async def serve(_request: web.Request) -> web.Response:
        return web.Response(text="response", status=status)

    browser = await browsers.get("chromium")
    app = web.Application()
    _ = app.router.add_get("/", serve)
    async with ephemeral_web_server(app) as url:
        routes = CrawlProxy(url, {"test": {"server": "http://proxy.invalid"}})
        assert await routes.select(browser, "default") is None


async def test_concurrent_crawls_share_one_stalled_document_probe(browsers: Browsers) -> None:
    release = asyncio.Event()
    calls = 0

    async def stall(request: web.Request) -> web.StreamResponse:
        nonlocal calls
        calls += 1
        response = web.StreamResponse(status=200, headers={"Content-Type": "text/html"})
        _ = await response.prepare(request)
        await response.write(b"<html>")
        _ = await release.wait()
        return response

    browser = await browsers.get("chromium")
    app = web.Application()
    _ = app.router.add_get("/", stall)
    async with ephemeral_web_server(app) as url:
        routes = CrawlProxy(url, {"test": {"server": "http://proxy.invalid"}})
        try:
            decisions = await asyncio.gather(*(routes.select(browser, "default") for _ in range(3)))
        finally:
            release.set()
        assert decisions == [{"server": "http://proxy.invalid"}] * 3
        assert await routes.select(browser, "default", initial_url="http://crawl.lvh.me/") is None
        assert await routes.select(browser, "default", initial_url="https://lvh.me.example.org/") == decisions[0]
        assert calls == 1
