"""Страницы, требующие конкретного элемента маршрута, включая отдельные точки входа."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

import pytest
from playwright.async_api import Page, expect

from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT
from tests.ui.e2e.ui_gallery import (
    APEX,
    CO,
    OUT,
    PRODUCT_PAGES,
    UI_HOST,
    VIEWPORTS,
    capture_page,
    capture_screen,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(90)]

PUBLIC = {
    **PRODUCT_PAGES,
    "solutions/restaurant": "solution-restaurant-page",
    "solutions/coffee-shop": "solution-coffee-shop-page",
    "solutions/flowers": "solution-flowers-page",
    "solutions/lawyer": "solution-lawyer-page",
    **dict.fromkeys(("terms", "policy", "cookies", "consent/cookies"), "legal-page"),
    "roadmap": "roadmap-page",
    "support": "support-page",
    "about": "about-page",
    "blog": "blog-list-page",
    "demo/digital-workers": "landing-digital-workers-page",
    "desktop-auth": "desktop-auth-page",
}
ADMIN = {
    "lead-requests": "frontend-leads-requests-page",
    "platform-tracing": "frontend-tracing-page",
    "crawl-report": "frontend-crawl-report-page",
    "platform-billing": "frontend-billing-admin-page",
}
SERVICE = {
    "networkle/memory": (TEST_NETWORKLE_PORT, "networkle-memory-page"),
    "networkle/namespace_imports": (TEST_NETWORKLE_PORT, "networkle-namespace-tasks-page"),
    "networkle/namespaces/default": (TEST_NETWORKLE_PORT, "networkle-namespace-detail-page"),
    "stock/settings/container-types": (9026, "stock-container-types-page"),
    "sync/join/invalid-token-e2e": (9005, "sync-call-join-page"),
}


async def _inspect(page: Page, svc: str, url: str, tag: str) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    for size in ("desktop", "mobile"):
        await page.set_viewport_size(VIEWPORTS[size])
        await capture_page(page, svc, url, f"{svc}-app", size)
        screen = page.locator(tag).first
        await expect(screen).to_be_visible(timeout=8_000)
        if tag.startswith("solution-"):
            await expect(screen.locator("h1").first).to_be_visible()
        assert await screen.evaluate("""el => {
            const root = el.shadowRoot || el;
            return [...root.querySelectorAll('*')].some(child =>
                child.getBoundingClientRect().width > 0 && child.getBoundingClientRect().height > 0
                && child.textContent.trim().length > 0);
        }"""), tag
        if tag in {
            "legal-page",
            "roadmap-page",
            "about-page",
            "support-page",
            "blog-post-page",
            "blog-list-page",
            "landing-digital-workers-page",
        }:
            await expect(screen.locator("cosmic-scope")).to_be_visible()
            await expect(screen.locator("cosmic-scene")).to_have_count(0)
        assert not errors, errors


@pytest.mark.parametrize("path", PUBLIC)
async def test_public_page(ui_page_anonymous: Page, path: str) -> None:
    await _inspect(ui_page_anonymous, "frontend", f"{APEX}/{path}", PUBLIC[path])


@pytest.mark.parametrize("path", ADMIN)
async def test_system_page(
    path: str,
    system_admin_page_token: str,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]],
) -> None:
    page = await ui_authenticated_page_factory(system_admin_page_token)
    await _inspect(page, "frontend", f"http://system.{UI_HOST}:9004/{path}", ADMIN[path])


@pytest.mark.parametrize("path", SERVICE)
async def test_service_page(ui_page_system: Page, path: str) -> None:
    port, tag = SERVICE[path]
    await _inspect(ui_page_system, path.split("/")[0], f"{CO}:{port}/{path}", tag)


async def test_blog_post(ui_page_anonymous: Page) -> None:
    page = ui_page_anonymous
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    for size in ("desktop", "mobile"):
        await page.set_viewport_size(VIEWPORTS[size])
        await page.goto(f"{APEX}/blog", wait_until="networkidle")
        await page.locator("blog-list-page button.marketing-text-link").first.click()
        article = page.locator("blog-post-page")
        heading = article.locator("h1")
        await expect(heading).to_have_text(re.compile(r"\S"), timeout=15_000)
        await expect(heading).to_be_in_viewport()
        title = await heading.inner_text()
        await expect(article.locator("cosmic-scene")).to_have_count(0)
        for mode in ("app", "direct"):
            # По прямой ссылке сервер отдаёт самостоятельную HTML-версию статьи.
            if mode == "direct":
                response = await page.reload(wait_until="domcontentloaded")
                assert response and response.ok
                await expect(page.locator("main article h1, blog-post-page h1").first).to_have_text(
                    title
                )
            if size == "mobile" and mode == "direct":
                await page.set_viewport_size({"width": 320, "height": 640})
            await capture_screen(page, OUT / "frontend" / f"article_{mode}_{size}.png")
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert not errors, errors


async def test_terminal_entry(ui_page_anonymous: Page) -> None:
    page = ui_page_anonymous
    await page.set_viewport_size(VIEWPORTS["mobile"])
    await page.goto(f"{CO}:9026/stock/tsd", wait_until="domcontentloaded")
    login = page.locator("stock-tsd-login-page")
    await expect(login).to_be_visible(timeout=20_000)
    await expect(login.locator("input").first).to_be_visible()
    await capture_screen(page, OUT / "stock" / "terminal_login_mobile.png")
