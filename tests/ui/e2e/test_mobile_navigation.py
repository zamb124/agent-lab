"""Проверка навигации на телефоне с сенсорным вводом."""

import pytest
from playwright.async_api import Page, expect

from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT
from tests.ui.e2e.shop_e2e_helpers import shop_e2e_create_shop, shop_e2e_open_home
from tests.ui.e2e.ui_gallery import CO, OUT, capture_screen
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(90)]


@pytest.mark.timeout(240)
@pytest.mark.parametrize(("service", "path"), [
    ("frontend", "9004/dashboard"),
    ("networkle", f"{TEST_NETWORKLE_PORT}/networkle/notes"),
    ("office", "9008/documents/"),
    ("wiki", "9023/wiki/"),
])
async def test_mobile_service_switcher(ui_mobile_page: Page, service: str, path: str) -> None:
    """Вход в приложение с холодного старта и возврат из меню без смены маршрута."""
    page = ui_mobile_page
    await page.set_viewport_size({"width": 320, "height": 640})
    await page.goto(f"{CO}:{path}", wait_until="domcontentloaded")
    profile = page.locator("platform-bottom-nav button").last
    await expect(profile).to_be_visible(timeout=20_000)
    await expect(profile).to_be_in_viewport(ratio=1)
    route = page.url
    await profile.tap(timeout=5_000)
    sheet = page.locator("platform-service-switcher-sheet")
    await expect(sheet.locator(".panel")).to_be_visible()
    await capture_screen(page, OUT / service / "switcher_320_mobile.png")
    await sheet.locator(".close-btn").tap(timeout=5_000)
    await expect(sheet).to_be_hidden()
    await expect(page).to_have_url(route)
    await expect(profile).to_be_visible()


async def test_mobile_header_overflow(ui_mobile_page: Page) -> None:
    """На узком экране действия остаются доступны в меню и возвращаются в ряд после поворота."""
    page = ui_mobile_page
    await page.set_viewport_size({"width": 320, "height": 640})
    await page.goto(f"{CO}:{TEST_NETWORKLE_PORT}/networkle/notes", wait_until="domcontentloaded")
    header = page.locator("networkle-daily-notes-page page-header")
    more = header.locator(".more")
    await expect(more).to_be_visible(timeout=20_000)
    await expect(header.locator('button[slot="overflow"]')).to_have_count(2)
    await more.tap()
    summary = header.locator(".mobile-header-summary-btn")
    await expect(summary).to_be_visible()
    await capture_screen(page, OUT / "networkle" / "networkle_notes_menu_320_mobile.png")
    await page.keyboard.press("Escape")
    await expect(more).to_be_focused()
    await expect(more).to_have_attribute("aria-expanded", "false")
    await more.tap()
    await summary.tap()
    await expect(page.locator(".summary-overlay")).to_be_visible()
    await expect(more).to_have_attribute("aria-expanded", "false")
    await page.set_viewport_size({"width": 390, "height": 844})
    await expect(more).to_be_hidden()
    await expect(header.locator('button[slot="actions"]:visible')).to_have_count(5)


async def test_mobile_shop_context(ui_mobile_page: Page, shop_ui: AppUI, unique_id: str) -> None:
    page = ui_mobile_page
    await shop_e2e_open_home(page, shop_ui)
    tabs = page.locator("platform-bottom-nav button")
    await expect(tabs).to_have_count(2)
    await shop_e2e_create_shop(page, f"Кафе {unique_id}")
    menu_url = page.url
    await expect(tabs).to_have_count(4)
    await expect(page.locator("shop-menu-page platform-empty-state[icon=tag]")).to_be_visible(timeout=15_000)
    await page.locator("glass-toast:visible").first.wait_for(state="hidden", timeout=10_000)
    product_list = page.locator("shop-menu-page .list:has(> platform-empty-state[icon=tag])")
    assert await product_list.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    await capture_screen(page, OUT / "shop" / "menu_mobile.png")
    await tabs.nth(2).tap()
    await expect(page.locator("shop-orders-page")).to_be_visible()
    await expect(page).to_have_url(menu_url.removesuffix("/menu") + "/orders")
    await expect(page.locator("shop-orders-page platform-empty-state[icon=scroll-text]")).to_be_visible(timeout=15_000)
    await capture_screen(page, OUT / "shop" / "orders_mobile.png")
    await tabs.nth(1).tap()
    await expect(page).to_have_url(menu_url)
    await tabs.first.tap()
    await expect(tabs).to_have_count(2)


async def test_mobile_geo_tabs(ui_mobile_page: Page) -> None:
    page = ui_mobile_page
    await page.goto(f"{CO}:9028/geo/", wait_until="domcontentloaded")
    tabs = page.locator("platform-bottom-nav button")
    await expect(tabs).to_have_count(5)
    for index, route in enumerate(("sources", "addresses", "route-lab", "overview"), start=1):
        tab = tabs.nth(index % 4)
        await tab.tap()
        await expect(page.locator(f"geo-{route}-page")).to_be_visible()
        await expect(tab).to_have_attribute("aria-selected", "true")
    await page.locator("geo-overview-page page-header platform-button").tap()
    await expect(page.locator("geo-map-lab-page")).to_be_visible()
    await expect(tabs.first).to_have_attribute("aria-selected", "true")
    await page.set_viewport_size({"width": 640, "height": 320})
    launcher = page.locator("flow-ui-drawer .launcher")
    await expect(launcher).to_have_css("width", "48px")
    button = await launcher.bounding_box()
    profile = await tabs.last.bounding_box()
    assert profile and button
    assert profile["x"] + profile["width"] <= button["x"]
    assert profile["y"] <= button["y"] <= profile["y"] + profile["height"] - button["height"]
    await page.set_viewport_size({"width": 390, "height": 844})
    await tabs.last.tap()
    await expect(page.locator("platform-service-switcher-sheet")).to_be_visible()
    await capture_screen(page, OUT / "geo" / "profile_mobile.png")


async def test_mobile_flow_palette(ui_mobile_page: Page) -> None:
    page = ui_mobile_page
    await page.goto(f"{CO}:9001/flows/example_react/editor", wait_until="domcontentloaded")
    button = page.locator("flow-editor-page [data-action=toggle-palette]")
    palette = page.locator("#node-palette")
    await expect(button).to_be_visible()
    await expect(palette).to_be_hidden()
    await button.tap()
    await expect(palette).to_be_visible()
    await capture_screen(page, OUT / "flows" / "palette_mobile.png")
    panel = await palette.bounding_box()
    launcher = await page.locator("flow-ui-drawer .launcher").bounding_box()
    assert panel and launcher
    assert panel["x"] + panel["width"] <= launcher["x"] or panel["y"] + panel["height"] <= launcher["y"]
    await button.tap()
    await expect(palette).to_be_hidden()
    await expect(page.locator("flows-flow-canvas")).to_be_visible()


async def test_mobile_suggestions_workspace(ui_mobile_page: Page) -> None:
    """Из пустой очереди можно выбрать пространство без доступа к боковой панели."""
    page = ui_mobile_page
    await page.goto(f"{CO}:{TEST_NETWORKLE_PORT}/networkle/suggests", wait_until="domcontentloaded")
    queue = page.locator("networkle-suggests-page")
    choose = queue.locator("platform-empty-state[icon=folder] platform-button")
    await expect(choose).to_be_visible(timeout=20_000)
    await choose.tap()
    picker = page.locator("networkle-workspace-picker-sheet")
    await picker.locator(".ws-item").nth(1).tap()
    await expect(picker).to_be_hidden()
    await expect(queue.locator(".namespace-line")).to_be_visible()
    await expect(queue.locator("page-header platform-button[icon=refresh] button")).to_be_enabled()
    await capture_screen(page, OUT / "networkle" / "networkle_suggests_selected_mobile.png")
