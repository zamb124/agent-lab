"""Контракт BrowserControlAdapter: Playwright vs заглушки."""

from __future__ import annotations

import pytest

from apps.browser.services.runtime_facade import BrowserRuntimeFacade
from apps.browser.services.stub_control_adapters import AgentBrowserAdapter, BrowserUseAdapter
from core.clients.browser.control_types import BrowserCapabilityError
from tests.browser._runtime import acquire_request


def test_playwright_adapter_features(browser_runtime: BrowserRuntimeFacade) -> None:
    f = browser_runtime.control_adapter.features()
    assert f.supports_ax_tree is True
    assert f.supports_selector_map is False


@pytest.mark.asyncio
async def test_browser_use_stub_raises_capability() -> None:
    ad = BrowserUseAdapter()
    assert ad.features().supports_ax_tree is False
    req = acquire_request("stub", "stub")
    with pytest.raises(BrowserCapabilityError) as ei:
        await ad.start(req)
    assert ei.value.code == "backend_not_configured"


@pytest.mark.asyncio
async def test_agent_browser_stub_stop_is_noop() -> None:
    ad = AgentBrowserAdapter()
    await ad.stop(object())  # pyright: ignore[reportArgumentType]
