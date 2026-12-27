"""Browser one-shot crawl fetch API (real Playwright when CDP is configured)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from httpx2 import AsyncClient

from core.clients.browser.crawl_fetch_types import BrowserCrawlFetchResponse

pytestmark = [pytest.mark.integration]


@pytest.mark.e2e
@pytest.mark.asyncio
@pytest.mark.timeout(180, func_only=True)
async def test_crawl_fetch_returns_html_from_example_com(browser_client_http: AsyncClient) -> None:
    response = await browser_client_http.post(
        "/browser/api/v1/control/crawl/fetch",
        json={
            "url": "https://example.com",
            "wait_policy": "domcontentloaded",
            "navigation_timeout_ms": 60_000,
        },
    )
    assert response.status_code == 200, response.text
    payload = BrowserCrawlFetchResponse.model_validate_json(response.content)
    assert "example.com" in payload.final_url
    assert payload.status_code == 200
    assert "Example Domain" in payload.html


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_dsd_ready_does_not_wait_for_unrelated_resource(browser_client_http: AsyncClient) -> None:
    # Keep the child document open so DOMContentLoaded fires but load cannot fire.
    # This runs entirely in Chromium, including when CDP lives in another container.
    page = """
        <section id="ready"><template shadowrootmode="open" shadowrootserializable>
            <p>Rendered content</p>
        </template></section>
        <iframe></iframe>
        <script>
            const pending = document.querySelector("iframe").contentDocument;
            pending.open();
            pending.write("<p>pending</p>");
            window.addEventListener("load", () => document.body.dataset.finished = "yes");
        </script>
    """
    response = await browser_client_http.post(
        "/browser/api/v1/control/crawl/fetch",
        json={
            "url": "data:text/html," + quote(page),
            "html_capture": "dsd",
            "wait_selector": "#ready",
            "navigation_timeout_ms": 5000,
        },
    )
    assert response.status_code == 200, response.text
    html = BrowserCrawlFetchResponse.model_validate_json(response.content).html
    assert 'shadowrootmode="open"' in html
    assert "<p>Rendered content</p>" in html
    assert 'data-finished="yes"' not in html
