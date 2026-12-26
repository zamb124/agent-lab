"""Проверка навигации на телефоне с сенсорным вводом."""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from playwright.async_api import Page, expect

from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_dismiss_pwa_install_banner,
    flows_doc_flow_id,
    flows_graph_payload,
)
from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_e2e_open_with_namespace,
)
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


async def test_mobile_header_overflow(
    ui_mobile_page: Page, office_ui: AppUI, unique_id: str, frontend_di, auth_token_system: str,
) -> None:
    """Доступность меню команд и сводки на узком экране."""
    page = ui_mobile_page
    await page.set_viewport_size({"width": 320, "height": 640})
    namespace = await office_e2e_open_with_namespace(office_ui, page, unique_id, di=frontend_di)
    # The empty-catalog landing page has no file commands once loading finishes.
    _ = await office_api_create_catalog(office_ui.origin, auth_token_system, unique_id, namespace=namespace)
    _ = await page.reload(wait_until="domcontentloaded")
    toolbar = page.locator("office-file-toolbar page-header")
    more = toolbar.get_by_role("button", name="Ещё действия")
    await expect(more).to_be_visible(timeout=20_000)
    await expect(more).to_be_in_viewport(ratio=1)
    await more.tap()
    refresh = toolbar.locator('platform-button[slot="more"][icon="refresh"]')
    await expect(refresh).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(more).to_be_focused()
    await expect(more).to_have_attribute("aria-expanded", "false")
    await more.tap()
    await refresh.tap()
    await expect(more).to_have_attribute("aria-expanded", "false")

    await page.goto(f"{CO}:{TEST_NETWORKLE_PORT}/networkle/notes", wait_until="domcontentloaded")
    notes = page.locator("networkle-daily-notes-page")
    summary = notes.locator(".context-rail > summary")
    await expect(summary).to_be_visible()
    await summary.tap()
    await expect(notes.locator(".summary-panel")).to_be_visible()
    await capture_screen(page, OUT / "networkle" / "networkle_notes_menu_320_mobile.png")
    await page.set_viewport_size({"width": 390, "height": 844})
    await expect(notes.locator("page-header .journal-actions .cta-btn")).to_be_in_viewport(ratio=1)


async def test_mobile_shop_context(ui_mobile_page: Page, shop_ui: AppUI, unique_id: str) -> None:
    page = ui_mobile_page
    await shop_e2e_open_home(page, shop_ui)
    tabs = page.locator("platform-bottom-nav button")
    await expect(tabs).to_have_count(2)
    await shop_e2e_create_shop(page, f"Кафе {unique_id}")
    menu_url = page.url
    await expect(tabs).to_have_count(4)
    await expect(page.locator("shop-menu-page platform-empty-state[icon=tag]")).to_be_visible(timeout=15_000)
    toast = page.locator("glass-toast").filter(has_text="Магазин создан")
    await toast.get_by_role("button", name="Закрыть").tap()
    await expect(toast).to_be_hidden()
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


@pytest_asyncio.fixture
async def palette_editor_url(flows_shell: AppUI, auth_token_system: str, unique_id: str) -> AsyncIterator[str]:
    """Create an editable graph in this worker's company, independent of demo permissions."""
    flow_id = flows_doc_flow_id("palette", unique_id)
    graph = flows_graph_payload(flow_id, name="Мобильная палитра")
    try:
        _ = await flows_api_create_flow(flows_shell.origin, auth_token_system, graph)
        yield f"{flows_shell.origin}/flows/{flow_id}/editor"
    finally:
        await flows_api_delete_flow(flows_shell.origin, auth_token_system, flow_id)


async def test_mobile_flow_palette(ui_mobile_page: Page, palette_editor_url: str) -> None:
    page = ui_mobile_page
    await page.goto(palette_editor_url, wait_until="domcontentloaded")
    await flows_dismiss_pwa_install_banner(page)
    canvas = page.locator("flows-flow-canvas")
    await canvas.locator("g.node[data-node-id]").first.wait_for(state="attached", timeout=20_000)
    toggle = page.locator("flow-editor-page [data-action=toggle-palette]")
    button = toggle.get_by_role("button")
    palette = page.locator("#node-palette")
    await expect(button).to_be_visible()
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await expect(palette).to_be_hidden()
    await button.tap()
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await expect(palette).to_be_visible()
    await capture_screen(page, OUT / "flows" / "palette_mobile.png")
    # Editor exposes Lara in the header menu, never over the palette.
    await expect(page.locator("flow-ui-drawer .launcher")).to_be_hidden()
    await expect(toggle).to_be_in_viewport(ratio=1)
    await button.tap()
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await expect(palette).to_be_hidden()
    await expect(canvas).to_be_visible()


async def test_mobile_suggestions_workspace(ui_mobile_page: Page) -> None:
    """Из пустой очереди можно выбрать пространство без доступа к боковой панели."""
    page = ui_mobile_page
    await page.goto(f"{CO}:{TEST_NETWORKLE_PORT}/networkle/suggests", wait_until="domcontentloaded")
    queue = page.locator("networkle-suggests-page")
    choose = queue.locator("platform-empty-state[icon=folder] platform-button")
    await expect(choose).to_be_visible(timeout=20_000)
    await choose.tap()
    picker = page.locator("networkle-workspace-picker-sheet")
    await picker.locator('[role="menuitemradio"][data-menu-item]:not([data-menu-item=""])').first.tap()
    await expect(picker).to_be_hidden()
    await expect(queue.locator(".toolbar .filters")).to_be_visible()
    await expect(queue.locator("page-header platform-button[icon=refresh] button")).to_be_enabled()
    await capture_screen(page, OUT / "networkle" / "networkle_suggests_selected_mobile.png")
