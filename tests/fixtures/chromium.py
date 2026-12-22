"""One browser per run and launch profile. Worker connections own isolated contexts."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Literal

import pytest_asyncio
from playwright.async_api import Browser, Page, Playwright, ViewportSize, async_playwright

from scripts.testing.resources import BrowserProfile, ui_resource
from tests.fixtures.instances import Instances

type Frame = Literal["desktop", "mobile", "companion"]
VIEWPORTS: dict[Frame, ViewportSize] = {
    "desktop": ViewportSize(width=1440, height=900),
    "mobile": ViewportSize(width=390, height=844),
    "companion": ViewportSize(width=1512, height=860),
}


class Browsers:
    def __init__(self, driver: Playwright, lifetime: AsyncExitStack) -> None:
        self._driver = driver
        self._lifetime = lifetime
        self._instances = Instances(self._open)

    async def get(self, profile: BrowserProfile) -> Browser:
        return await self._instances.get(profile)

    @asynccontextmanager
    async def local_page(
        self, frame: Frame, *, scale: Literal[1, 2] = 1, motion: bool = True,
    ) -> AsyncIterator[Page]:
        """Standalone HTML. No tenant, gateway, permissions or platform scripts."""
        browser = await self.get("chromium")
        async with await browser.new_context(
            viewport=VIEWPORTS[frame],
            device_scale_factor=scale,
            reduced_motion="no-preference" if motion else "reduce",
        ) as context:
            yield await context.new_page()

    async def _open(self, profile: BrowserProfile) -> Browser:
        browser = await self.connect(profile)
        self._lifetime.push_async_callback(browser.close)
        return browser

    async def connect(self, profile: BrowserProfile) -> Browser:
        endpoint = await ui_resource(profile)
        engine = self._driver.webkit if profile == "webkit" else self._driver.chromium
        return await engine.connect(endpoint, timeout=30_000)


@pytest_asyncio.fixture(scope="session")
async def browsers() -> AsyncIterator[Browsers]:
    async with async_playwright() as driver, AsyncExitStack() as lifetime:
        yield Browsers(driver, lifetime)


@pytest_asyncio.fixture(scope="session")
async def _browser_session(browsers: Browsers) -> Browser:
    return await browsers.get("chromium")
