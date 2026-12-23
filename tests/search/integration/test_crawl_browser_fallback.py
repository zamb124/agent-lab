"""Browser fallback for crawl fetch when HTTP extraction is too short."""

from __future__ import annotations

import pytest

from apps.search.config import get_search_settings
from apps.search.services.crawl.fetch_service import CrawlFetchService
from core.clients.browser_fetch_client import BrowserFetchClient
from core.clients.service_client import ServiceClient

pytestmark = [pytest.mark.integration, pytest.mark.timeout(180, func_only=True)]


@pytest.fixture
def crawl_fetch(search_system_context) -> CrawlFetchService:
    _ = search_system_context
    return CrawlFetchService(
        browser_fetch_client=BrowserFetchClient(ServiceClient()),
        browser_fetch_timeout_seconds=get_search_settings().crawl.browser_fetch_timeout_seconds,
    )


@pytest.mark.asyncio
async def test_http_short_then_browser_fallback_succeeds(crawl_fetch: CrawlFetchService, js_page_url: str) -> None:
    result = await crawl_fetch.fetch_markdown(
        js_page_url,
        timeout_seconds=get_search_settings().crawl.http_timeout_seconds,
        min_extract_chars=80,
        browser_fallback_enabled=True,
    )
    assert result.fetch_transport == "browser"
    assert "browser fallback fixture" in result.markdown.lower()


@pytest.mark.asyncio
async def test_browser_fallback_disabled_raises_without_browser(
    crawl_fetch: CrawlFetchService, js_page_url: str,
) -> None:
    with pytest.raises(ValueError, match="extracted text too short"):
        await crawl_fetch.fetch_markdown(
            js_page_url,
            timeout_seconds=get_search_settings().crawl.http_timeout_seconds,
            min_extract_chars=80,
            browser_fallback_enabled=False,
        )
