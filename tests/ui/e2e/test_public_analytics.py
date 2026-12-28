"""Проверка сетевых запросов баннера и статического загрузчика без обращения к счётчику."""

from urllib.parse import urlsplit

import pytest
from playwright.async_api import Page, Route, expect

from tests.ui.e2e.ui_gallery import APEX


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_public_analytics_consent_network(ui_page_anonymous: Page) -> None:
    page = ui_page_anonymous
    external: list[str] = []
    tag = "https://mc.yandex.ru/metrika/tag.js?id=123456"
    version = "test.1"

    async def intercept_external(route: Route) -> None:
        request = route.request
        if urlsplit(request.url).hostname == urlsplit(APEX).hostname:
            # Для подставленного HTML Chromium блокирует переход из public в loopback.
            if request.url.startswith(f"{APEX}/static/frontend/") and request.frame.url == article:
                await route.fulfill(response=await route.fetch())
            else:
                await route.continue_()
            return
        external.append(request.url)
        await route.fulfill(content_type="text/javascript", body="")

    async def with_counter(route: Route) -> None:
        response = await route.fetch()
        bundle = await response.json()
        bundle["analytics_configured"] = True
        bundle["marketing"]["yandex_metrika_id"] = "123456"
        bundle["cookie_consent_text_version"] = version
        await route.fulfill(response=response, json=bundle)

    async def record(route: Route) -> None:
        await route.fulfill(json={
            **route.request.post_data_json,
            "cookie_consent_id": "consent-id",
            "created_at": "2026-12-28T00:00:00Z",
        })

    async def static_page(route: Route) -> None:
        await route.fulfill(
            content_type="text/html",
            body='<script type="module" src="/static/frontend/static-analytics.js"></script>',
        )

    article = f"{APEX}/test-static-page"
    await page.route("**/*", intercept_external)
    await page.route("**/api/public/site-bundle*", with_counter)
    await page.route("**/api/public/cookie-consent*", record)
    await page.route(article, static_page)
    await page.goto(f"{APEX}/", wait_until="networkidle")
    actions = page.locator("cookie-consent-banner .actions button")
    await expect(actions).to_have_count(3)
    assert external == []
    async with page.expect_response(tag):
        await actions.first.click()
    await expect(page.locator(f'script[src="{tag}"]')).to_have_count(1)
    assert external == [tag]
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda response: errors.append(response.url) if response.status >= 400 else None)
    await page.goto(article, wait_until="networkidle")
    assert not errors, errors
    assert external == [tag, tag]

    # Ранее разрешённая аналитика не действует при изменении редакции согласия.
    version = "test.2"
    external.clear()
    await page.reload(wait_until="networkidle")
    await page.goto(f"{APEX}/", wait_until="networkidle")
    await expect(actions).to_have_count(3)
    await actions.nth(1).click()
    await expect(page.locator("cookie-consent-banner .panel")).not_to_be_visible()
    await page.goto(article, wait_until="networkidle")
    assert not errors, errors
    assert external == []
