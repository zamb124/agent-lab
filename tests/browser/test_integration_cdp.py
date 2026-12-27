"""Real CDP calls against the stack Chromium. Each lease owns a unique session."""

import pytest

from apps.browser.services.runtime_facade import BrowserRuntimeFacade
from core.clients.browser.control_types import BrowserCapabilityError
from tests.browser._runtime import acquire_request, fetch_request

pytestmark = pytest.mark.timeout(60)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_acquire_fetch_release(browser_runtime: BrowserRuntimeFacade, unique_id: str, js_page_url: str) -> None:
    session_id = f"sess-{unique_id}"
    res = await browser_runtime.interactor.acquire(
        acquire_request(browser_runtime.settings.default_endpoint_key, session_id, initial_url=js_page_url)
    )
    try:
        fr = fetch_request(js_page_url)
        out = await browser_runtime.interactor.fetch(res.page, fr)
        assert out.status_code == 200
        assert out.final_url == js_page_url
    finally:
        await browser_runtime.interactor.release(res.page)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_control_adapter_navigate_disables_arbitrary_action_after_fetch(browser_runtime: BrowserRuntimeFacade, unique_id: str, js_page_url: str) -> None:
    session_id = f"sess-vis-{unique_id}"
    res = await browser_runtime.interactor.acquire(
        acquire_request(browser_runtime.settings.default_endpoint_key, session_id, initial_url=js_page_url)
    )
    try:
        fr = fetch_request(js_page_url)
        await browser_runtime.interactor.fetch(res.page, fr)
        out = await browser_runtime.control_adapter.navigate(res.page, fr)
        assert out.status_code == 200
        assert out.final_url == js_page_url
        with pytest.raises(BrowserCapabilityError, match="Arbitrary in-process browser actions are disabled"):
            await browser_runtime.control_adapter.run_action(res.page, "return 1;", timeout_ms=5_000)
    finally:
        await browser_runtime.interactor.release(res.page)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_save_restore_roundtrip(browser_runtime: BrowserRuntimeFacade, unique_id: str, js_page_url: str) -> None:
    session_id = f"sess-{unique_id}"
    res = await browser_runtime.interactor.acquire(
        acquire_request(browser_runtime.settings.default_endpoint_key, session_id, initial_url=js_page_url)
    )
    state_key: str | None = None
    try:
        page0 = res.page
        fr = fetch_request(js_page_url)
        out = await browser_runtime.control_adapter.navigate(page0, fr)
        assert out.status_code == 200
        assert out.final_url == js_page_url
        await page0.evaluate(
            """() => {
                localStorage.setItem("rt_local_key", "rt_local_value");
                sessionStorage.setItem("rt_sess_key", "rt_sess_value");
                return true;
            }"""
        )
        state_key = await browser_runtime.interactor.save_state(res.context, f"bucket-{unique_id}")
    finally:
        await browser_runtime.interactor.release(res.page)

    res2 = await browser_runtime.interactor.acquire(
        acquire_request(browser_runtime.settings.default_endpoint_key, f"{session_id}-b", restore_key=state_key)
    )
    try:
        page1 = res2.page
        got_local = await page1.evaluate("""() => localStorage.getItem("rt_local_key")""")
        got_sess = await page1.evaluate("""() => sessionStorage.getItem("rt_sess_key")""")
        assert got_local == "rt_local_value"
        assert got_sess == "rt_sess_value"
    finally:
        await browser_runtime.interactor.release(res2.page)
