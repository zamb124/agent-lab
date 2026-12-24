"""Проверяем аренду, жизненный цикл и обработчики событий на страницах Chromium."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page

import apps.browser.services.page_lease_manager as lease_module
from apps.browser.services.context_factory import ContextFactory
from apps.browser.services.page_lease_manager import PageLeaseManager
from core.config import ProxyConfig
from core.types import JsonObject
from tests.browser._runtime import crawl_signature
from tests.fixtures.auth import temporary_company_context
from tests.fixtures.chromium import Browsers


class Leases:
    def __init__(self, browser: Browser, *, max_contexts: int = 0) -> None:
        self.browser = browser
        self.events: list[JsonObject] = []
        self.manager = PageLeaseManager(
            ContextFactory(), page_event_logger=lambda _, event: self.events.append(event), max_contexts=max_contexts,
        )

    async def open(self, session: str, endpoint: str = "ep") -> Page:
        _, page, _ = await self.manager.lease_page(
            self.browser, endpoint, crawl_signature(), session,
            storage_state=None, session_mode="warm", page_ttl_sec=3600, warm_idle_sec=0,
        )
        return page


@pytest_asyncio.fixture
async def leases(browsers: Browsers) -> AsyncIterator[Leases]:
    leases = Leases(await browsers.get("chromium"))
    try:
        yield leases
    finally:
        await leases.manager.close_all()


async def test_concurrent_pages_share_their_session(leases: Leases) -> None:
    first, second = await asyncio.gather(leases.open("same"), leases.open("same"))
    assert first is not second
    assert first.context is second.context
    assert leases.manager.total_active_leases() == 2
    await leases.manager.kill_session("same")
    assert first.is_closed() and second.is_closed()


async def test_concurrent_contexts_respect_capacity(browsers: Browsers) -> None:
    pool = Leases(await browsers.get("chromium"), max_contexts=1)
    try:
        results = await asyncio.gather(pool.open("one"), pool.open("two"), return_exceptions=True)
        page, = [result for result in results if isinstance(result, Page)]
        error, = [result for result in results if isinstance(result, RuntimeError)]
        assert "Context ceiling reached" in str(error)
        assert not page.is_closed() and pool.manager.total_active_contexts() == 1
        await pool.manager.release_page(page, warm_idle_sec=0)
        assert page.is_closed()
        assert not (await pool.open("next")).is_closed()
    finally:
        await pool.manager.close_all()


async def test_kill_session_closes_all_pages(leases: Leases) -> None:
    lm = leases.manager
    first = await leases.open("sess-a")
    second = await leases.open("sess-a")
    assert first.context is second.context
    assert first.context.pages == [first, second]
    assert lm.total_active_contexts() == 1
    await lm.kill_session("sess-a")
    assert first.is_closed() and second.is_closed()
    assert first.context not in leases.browser.contexts
    assert lm.total_active_contexts() == lm.total_active_leases() == 0
    assert await lm.is_session_recently_closed("sess-a")
    assert not await lm.is_session_recently_closed("sess-never")


async def test_get_page_for_session_requires_single_lease(leases: Leases) -> None:
    lm = leases.manager
    page = await leases.open("sess-one")
    assert await lm.get_page_for_session("sess-one") is page
    record = await lm.begin_human_takeover("sess-one", owner="operator")
    assert await lm.end_human_takeover("sess-one") == record
    assert await lm.end_human_takeover("sess-one") is None
    await lm.release_page(page, warm_idle_sec=30)
    with pytest.raises(KeyError, match="No active page"):
        _ = await lm.end_human_takeover("sess-one")


async def test_get_page_for_session_multiple_pages_raises(leases: Leases) -> None:
    _ = await leases.open("sess-dup")
    _ = await leases.open("sess-dup")
    with pytest.raises(RuntimeError, match="Expected one page"):
        _ = await leases.manager.get_page_for_session("sess-dup")
    with pytest.raises(RuntimeError, match="Expected one page"):
        _ = await leases.manager.end_human_takeover("sess-dup")


async def test_release_unknown_page_raises(leases: Leases) -> None:
    page = await leases.open("owner")
    with pytest.raises(RuntimeError, match="not registered"):
        await PageLeaseManager(ContextFactory()).release_page(page, warm_idle_sec=0)


async def test_endpoint_drain_blocks_only_selected_endpoint(leases: Leases) -> None:
    leases.manager.set_endpoint_drain("ep-a", True)
    with pytest.raises(RuntimeError, match="endpoint=ep-a"):
        _ = await leases.open("sess-a", "ep-a")
    page = await leases.open("sess-b", "ep-b")
    assert not page.is_closed()


async def test_page_event_budget_suppresses_flood_and_flushes(leases: Leases) -> None:
    page = await leases.open("sess-ev")
    budget = lease_module._PAGE_EVENT_BUDGET  # pyright: ignore[reportPrivateUsage]
    _ = await page.evaluate(
        "(count) => { for (let i = 0; i < count; ++i) console.warn('flood', i); }", budget + 50
    )
    assert len([e for e in leases.events if e["kind"] == "console"]) == budget
    await leases.manager.kill_session("sess-ev")
    summaries = [e for e in leases.events if e["kind"] == "events_suppressed"]
    assert len(summaries) == 1
    assert summaries[0]["suppressed_total"] == 50


async def test_failed_request_event(leases: Leases) -> None:
    page = await leases.open("sess-failed")
    url = "http://127.0.0.1:1/unavailable"
    async with page.expect_event("requestfailed"):
        _ = await page.evaluate("url => fetch(url).catch(() => null)", url)
    failed = [e for e in leases.events if e["kind"] == "requestfailed"]
    assert len(failed) == 1
    assert failed[0]["url"] == url and failed[0]["method"] == "GET"
    assert failed[0]["failure"]


async def test_navigate_locks_pruned_for_dead_sessions(leases: Leases) -> None:
    lm = leases.manager
    page = await leases.open("sess-lock")
    async with lm.session_navigate_exclusive("sess-lock"):
        pass
    await lm.release_page(page, warm_idle_sec=0)
    await lm.sweep_expired(warm_idle_sec=0)
    assert "sess-lock" not in lm._navigate_locks  # pyright: ignore[reportPrivateUsage]

@pytest.mark.parametrize("policy", [
    ProxyConfig(browser="blocked"),
    ProxyConfig(browser="proxy", enabled=False, proxies=["https://proxy.invalid"]),
    ProxyConfig(browser="proxy", enabled=True, proxies=[]),
    ProxyConfig(browser="proxy", enabled=True, proxies=["http://proxy.invalid"]),
])
async def test_no_browser_context_on_denied_route(browsers: Browsers, policy: ProxyConfig) -> None:
    browser = await browsers.get("chromium")
    factory = ContextFactory(proxy=policy)
    with pytest.raises(ValueError, match="Browser"):
        _ = await factory.route(browser, "default", crawl_signature())


async def test_server_route_binding_and_restore(browsers: Browsers) -> None:
    browser = await browsers.get("chromium")
    policy = ProxyConfig(browser="proxy", enabled=True, proxies=["https://user:pass@proxy.invalid:8080"])
    factory = ContextFactory(proxy=policy)
    route, proxy = await factory.route(browser, "default", crawl_signature())
    assert proxy is not None and proxy.get("server") == "https://proxy.invalid:8080"
    assert proxy.get("bypass") == "<-loopback>"
    assert "pass" not in route and "user" not in route and "proxy.invalid" not in route
    saved = replace(crawl_signature(), route_id=route).stable_hash()
    policy.proxies.insert(0, "https://another.invalid:8080")
    assert await factory.route(browser, "default", crawl_signature(), restore_signature_hash=saved) == (route, proxy)
    policy.proxies.pop()
    with pytest.raises(ValueError, match="another browser route"):
        _ = await factory.route(browser, "default", crawl_signature(), restore_signature_hash=saved)
    manager = PageLeaseManager(factory)
    with pytest.raises(ValueError, match="another browser route"):
        _ = await manager.lease_page(
            browser, "default", crawl_signature(), "new", storage_state=None,
            restore_signature_hash="different", session_mode="restore", page_ttl_sec=60, warm_idle_sec=0,
        )

async def test_foreign_session_cannot_be_read_reused_or_closed(leases: Leases) -> None:
    with temporary_company_context("browser-company-one"):
        page = await leases.open("private")
    with temporary_company_context("browser-company-two"):
        with pytest.raises(KeyError):
            _ = await leases.manager.get_page_for_session("private")
        with pytest.raises(KeyError):
            _ = await leases.open("private")
        with pytest.raises(KeyError):
            await leases.manager.kill_session("private")
        with pytest.raises(KeyError):
            _ = await leases.manager.begin_human_takeover("private", owner="operator")
    with temporary_company_context("browser-company-one"):
        assert await leases.manager.get_page_for_session("private") is page

async def test_revoked_context_can_only_be_closed(browsers: Browsers) -> None:
    policy = ProxyConfig(browser="direct")
    manager = PageLeaseManager(ContextFactory(proxy=policy))
    browser = await browsers.get("chromium")
    _, page, _ = await manager.lease_page(
        browser, "default", crawl_signature(), "revoked", storage_state=None,
        session_mode="warm", page_ttl_sec=60, warm_idle_sec=0,
    )
    policy.browser = "blocked"
    with pytest.raises(RuntimeError, match="revoked"):
        _ = await manager.get_page_for_session("revoked")
    await manager.kill_session("revoked")
    assert page.is_closed()
