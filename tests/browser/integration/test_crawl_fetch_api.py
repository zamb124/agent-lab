"""Browser one-shot crawl fetch API (real Playwright when CDP is configured)."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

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
    payload = response.json()
    assert "example.com" in payload["final_url"]
    assert payload["status_code"] == 200
    assert isinstance(payload["html"], str)
    assert "Example Domain" in payload["html"]
    assert isinstance(payload["anti_bot_signals"], dict)
