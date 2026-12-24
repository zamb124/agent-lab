"""Soak: многократный acquire/fetch/release (последовательно)."""

import pytest

from apps.browser.services.runtime_facade import BrowserRuntimeFacade
from tests.browser._runtime import acquire_request, fetch_request


@pytest.mark.slow
@pytest.mark.integration
@pytest.mark.asyncio
async def test_soak_100_acquire_fetch_release(
    browser_runtime: BrowserRuntimeFacade, unique_id: str, js_page_url: str,
) -> None:
    interactor = browser_runtime.interactor
    request = fetch_request(js_page_url)
    for i in range(100):
        lease = await interactor.acquire(acquire_request(
            browser_runtime.settings.default_endpoint_key, f"soak-{unique_id}-{i}", initial_url=request.url,
        ))
        try:
            out = await interactor.fetch(lease.page, request)
            assert out.status_code == 200
            assert out.final_url == js_page_url
        finally:
            await interactor.release(lease.page)
