"""Page constructors with one teardown owner per test, even if setup fails."""

from contextlib import AsyncExitStack
from dataclasses import dataclass

from playwright.async_api import Browser, BrowserContext, Page

from tests.fixtures.chromium import VIEWPORTS, Frame
from tests.ui.browser_auth import add_auth_token_cookie
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.perf.collector import get_current_collector

_FORCE_LIGHT_THEME_INIT_SCRIPT = """
(() => {
    try {
        window.localStorage.setItem('platform:core:theme', 'light');
        // Ключ совпадает с DISMISS_KEY pwa-install-banner — баннер не показывается.
        window.localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');
    } catch (_) {}
    const root = document.documentElement;
    if (root) {
        root.removeAttribute('data-platform-theme-lock');
        root.setAttribute('data-theme', 'light');
    }
})();
"""


_SHOT_THEME = """
try {
    window.localStorage.setItem('platform:core:theme', 'dark');
    window.localStorage.setItem('platform:core:locale', 'ru');
} catch (_) {}
"""


@dataclass(frozen=True, slots=True)
class Pages:
    browser: Browser
    lifetime: AsyncExitStack

    async def _context(
        self, frame: Frame, *, scoped: bool, shot: bool = False, motion: bool = False,
    ) -> BrowserContext:
        # A narrow screenshot is a desktop layout at mobile width. E2E mobile
        # also emulates touch and the mobile viewport.
        mobile = frame == "mobile" and not shot
        context = await self.browser.new_context(
            viewport=VIEWPORTS[frame],
            device_scale_factor=2,
            is_mobile=mobile,
            has_touch=mobile,
            color_scheme="light",
            locale="ru" if shot else None,
            reduced_motion="reduce" if shot and not motion else "no-preference",
            extra_http_headers=ui_e2e_scope_headers() if scoped else None,
        )
        self.lifetime.push_async_callback(context.close)
        await context.add_init_script(_SHOT_THEME if shot else _FORCE_LIGHT_THEME_INIT_SCRIPT)
        if not shot:
            await context.grant_permissions(["clipboard-read", "clipboard-write", "camera", "microphone"])
            collector = get_current_collector()
            if collector is not None:
                await collector.attach_to_context(context)
                self.lifetime.push_async_callback(collector.capture_context, context)
        return context

    async def anonymous(self) -> Page:
        # No extra HTTP headers on public embed pages, to avoid a CORS preflight.
        return await (await self._context("desktop", scoped=False)).new_page()

    async def authenticated(self, token: str, *, mobile: bool = False) -> Page:
        context = await self._context("mobile" if mobile else "desktop", scoped=True)
        await add_auth_token_cookie(context, token)
        return await context.new_page()

    async def shot(self, token: str | None = None, *, frame: Frame = "desktop", motion: bool = False) -> Page:
        context = await self._context(frame, scoped=True, shot=True, motion=motion)
        if token is not None:
            await add_auth_token_cookie(context, token)
        return await context.new_page()
