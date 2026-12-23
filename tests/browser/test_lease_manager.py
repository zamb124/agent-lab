"""Проверяем аренду, жизненный цикл и обработчики событий на страницах Chromium."""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page

import apps.browser.services.page_lease_manager as lease_module
from apps.browser.services.context_factory import ContextFactory
from apps.browser.services.page_lease_manager import PageLeaseManager
from core.types import JsonObject
from tests.browser._runtime import crawl_signature
from tests.fixtures.chromium import Browsers


class Leases:
    def __init__(self, browser: Browser) -> None:
        self.browser = browser
        self.events: list[JsonObject] = []
        self.manager = PageLeaseManager(
            ContextFactory(), page_event_logger=lambda _, event: self.events.append(event)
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


async def test_kill_session_closes_all_pages(leases: Leases) -> None:
    lm = leases.manager
    first = await leases.open("sess-a")
    second = await leases.open("sess-a")
    assert first.context is second.context
    assert first.context.pages == [first, second]
    assert lm.total_active_contexts() == 1
    await lm.kill_session("sess-a", warm_idle_sec=0)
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
    await leases.manager.kill_session("sess-ev", warm_idle_sec=0)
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
