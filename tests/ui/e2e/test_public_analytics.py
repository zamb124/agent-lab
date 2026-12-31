"""Проверка сетевых запросов баннера и статического загрузчика без обращения к счётчику."""

import asyncio
from urllib.parse import urlsplit

import pytest
from playwright.async_api import Page, Route, expect

from core.types import require_json_object
from tests.ui.e2e.ui_gallery import APEX, OUT, capture_screen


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

    checks: list[str] = []

    async def record(route: Route) -> None:
        if route.request.url.endswith("/check"):
            assert route.request.method == "POST"
            assert "referer" not in route.request.headers
            assert route.request.post_data_json == {
                "cookie_consent_id": "consent-id", "consent_text_version": version, "counter_id": "123456",
            }
            checks.append(version)
            await route.fulfill(content_type="application/json", body="true")
            return
        await route.fulfill(json={
            **require_json_object(route.request.post_data_json),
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
    await page.route("**/api/public/cookie-consent", record)
    await page.route("**/api/public/cookie-consent/check", record)
    await page.route(article, static_page)
    await page.goto(f"{APEX}/", wait_until="networkidle")
    actions = page.locator("cookie-consent-banner .actions button")
    await expect(actions).to_have_count(3)
    assert external == []
    await capture_screen(page, OUT / "contracts" / "consent-choices.png")
    async with page.expect_response(tag, timeout=8000):
        await actions.first.click()
    await expect(page.locator("cookie-consent-banner .panel")).not_to_be_visible()
    await expect(page.locator(f'script[src="{tag}"]')).to_have_count(1)
    assert external == [tag]
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda response: errors.append(response.url) if response.status >= 400 else None)
    await page.goto(article, wait_until="networkidle")
    assert not errors, errors
    assert external == [tag, tag]
    assert checks == [version, version]

    # Ранее разрешённая аналитика не действует при изменении редакции согласия.
    version = "test.2"
    external.clear()
    await page.reload(wait_until="networkidle")
    await page.goto(f"{APEX}/", wait_until="networkidle")
    await expect(actions).to_have_count(3)
    for width, height in ((390, 844), (320, 568)):
        await page.set_viewport_size({"width": width, "height": height})
        accept, refuse = await actions.first.bounding_box(), await actions.nth(1).bounding_box()
        assert accept and refuse
        assert accept["width"] == refuse["width"] and accept["height"] == refuse["height"] >= 44
        assert accept["y"] == refuse["y"] and accept["x"] + accept["width"] < refuse["x"]
        assert await actions.evaluate_all("buttons => buttons.every(b => b.scrollWidth <= b.clientWidth)")
        hero = await page.locator("landing-hero .hero-cta-row").bounding_box()
        banner = await page.locator("cookie-consent-banner .panel").bounding_box()
        assert hero and banner and hero["y"] + hero["height"] <= banner["y"], (hero, banner)
        await expect(actions.last).to_be_in_viewport(ratio=1)
        await capture_screen(page, OUT / "contracts" / f"consent-renew-{width}.png")
    await actions.nth(1).click()
    await expect(page.locator("cookie-consent-banner .panel")).not_to_be_visible()
    await page.goto(article, wait_until="networkidle")
    assert not errors, errors
    assert external == []


@pytest.mark.e2e
@pytest.mark.timeout(90)
@pytest.mark.parametrize("case", ["late-approval", "late-check", "revoked", "offline", "storage", "withdraw", "withdraw-offline", "withdraw-reload"])
async def test_public_analytics_stays_off(ui_page_anonymous: Page, case: str) -> None:
    """No third-party request even when a refusal in another tab overtakes the server response."""
    page = ui_page_anonymous
    external: list[str] = []
    waiting, resume, checked = asyncio.Event(), asyncio.Event(), asyncio.Event()
    marker = "private-test-marker"
    calls: list[str] = []

    async def intercept(route: Route) -> None:
        request = route.request
        url = urlsplit(request.url)
        if url.hostname != urlsplit(APEX).hostname:
            external.append(request.url)
            await route.fulfill(content_type="text/javascript", body="")
        elif url.path.endswith("/api/public/site-bundle"):
            response = await route.fetch()
            bundle = await response.json()
            bundle["analytics_configured"] = True
            bundle["marketing"]["yandex_metrika_id"] = "123456"
            bundle["cookie_consent_text_version"] = "test.1"
            await route.fulfill(response=response, json=bundle)
        elif url.path.endswith("/cookie-consent/check"):
            calls.append("check")
            assert marker not in str(request.post_data) and "referer" not in request.headers
            if case == "late-check":
                waiting.set()
                await resume.wait()
            if case == "offline":
                await route.abort()
            else:
                await route.fulfill(content_type="application/json", body="false" if case == "revoked" else "true")
            checked.set()
        elif url.path.endswith("/cookie-consent"):
            assert "referer" not in request.headers and "cookie" not in await request.all_headers()
            data = require_json_object(request.post_data_json)
            decision = data["decision"]
            assert isinstance(decision, str)
            calls.append(decision)
            if decision == "custom":
                assert data["analytics_allowed"] is False
                assert data["supersedes_cookie_consent_id"] == "consent-accept_all"
                if case.startswith("withdraw-") and calls.count("custom") == 1:
                    await route.abort()
                    return
            if case == "late-approval" and decision == "accept_all":
                waiting.set()
                await resume.wait()
            await route.fulfill(json={
                **data, "cookie_consent_id": "consent-" + decision,
                "created_at": "2026-12-28T00:00:00Z",
            })
        else:
            await route.continue_()

    await page.context.route("**/*", intercept)
    if case == "storage":
        await page.add_init_script("""{
            const get = Storage.prototype.getItem, set = Storage.prototype.setItem, remove = Storage.prototype.removeItem;
            for (const [name, original] of [['getItem',get],['setItem',set],['removeItem',remove]]) {
                Storage.prototype[name] = function(key, ...args) {
                    if (key.endsWith(':cookie_consent')) throw new DOMException('Storage denied', 'SecurityError');
                    return original.call(this, key, ...args);
                };
            }
        }""")
    try:
        await page.goto(f"{APEX}/?source={marker}", wait_until="networkidle")
        choices = "cookie-consent-banner .actions button"
        actions = page.locator(choices)
        await expect(actions).to_have_count(3)
        if case.startswith("late-"):
            second = await page.context.new_page()
            await second.goto(f"{APEX}/", wait_until="networkidle")
            await expect(second.locator(choices)).to_have_count(3)
            await actions.first.click()
            await asyncio.wait_for(waiting.wait(), timeout=12)
            await second.locator(choices).nth(1).click()
            await expect(second.locator(choices).first).not_to_be_visible()
            resume.set()
            await expect(actions.first).not_to_be_visible()
            await page.wait_for_load_state("networkidle")
            await second.close()
        elif case.startswith("withdraw"):
            tag = "https://mc.yandex.ru/metrika/tag.js?id=123456"
            async with page.expect_response(tag):
                await actions.first.click()
            assert external == [tag]
            second = await page.context.new_page()
            await second.set_viewport_size({"width": 320, "height": 568})
            await second.goto(f"{APEX}/cookies?settings=1", wait_until="networkidle")
            switch = second.locator("cookie-consent-banner [role=switch]").last
            await expect(switch).to_have_attribute("aria-checked", "true")
            await switch.click()
            await expect(switch).to_have_attribute("aria-checked", "false")
            assert external == [tag, tag]
            external.clear()
            await expect(second.locator(choices)).to_be_in_viewport(ratio=1)
            await capture_screen(second, OUT / "contracts" / "consent-settings-320.png")
            async with page.expect_event("framenavigated"):
                await second.locator(choices).click()
            if case.startswith("withdraw-"):
                await expect(second.locator("cookie-consent-banner [role=alert]")).to_be_visible()
                await expect(second.locator(choices)).to_be_in_viewport(ratio=1)
                await capture_screen(second, OUT / "contracts" / "consent-offline-320.png")
                await expect(second.locator(choices)).to_be_enabled()
                assert calls == ["accept_all", "check", "check", "custom"]
                if case == "withdraw-reload":
                    await second.reload(wait_until="networkidle")
                    assert external == []
                    await expect(second.locator(choices)).to_have_count(3)
                    await second.locator(choices).last.click()
                    await expect(switch).to_have_attribute("aria-checked", "false")
                await second.locator(choices).click()
            await second.wait_for_load_state("networkidle")
            await expect(second).to_have_url(f"{APEX}/cookies")
            await expect(second.locator("cookie-consent-banner")).not_to_be_visible()
            assert await second.evaluate("JSON.parse(localStorage.getItem('platform:frontend:cookie_consent')).analyticsAllowed") is False
            assert calls == ["accept_all", "check", "check", "custom"] + (["custom"] if case.startswith("withdraw-") else [])
            await second.close()
        elif case == "storage":
            await actions.first.click()
            await expect(page.locator("cookie-consent-banner [role=alert]")).to_be_visible()
            await capture_screen(page, OUT / "contracts" / "consent-storage-disabled.png")
            await actions.nth(1).click()
            await expect(actions.first).not_to_be_visible()
            assert calls == ["necessary_only"]
        else:
            async with page.expect_request("**/cookie-consent/check"):
                await actions.first.click()
            await asyncio.wait_for(checked.wait(), timeout=6)
            assert calls == ["accept_all", "check"]
            await expect(actions.first).not_to_be_visible()
        await page.reload(wait_until="networkidle")
        if case in ("revoked", "offline"):
            await expect(actions.first).not_to_be_visible()
            assert calls == ["accept_all", "check", "check"]
            assert await page.evaluate("localStorage.getItem('platform:frontend:lead_attribution')") is None
        if case.startswith("late-"):
            assert await page.evaluate("JSON.parse(localStorage.getItem('platform:frontend:cookie_consent')).analyticsAllowed") is False
        assert external == []
    finally:
        resume.set()
        await page.context.unroute("**/*", intercept)
