"""Проверка загрузки и геометрии сервисов на трёх размерах экрана.

Запуск через make test ONLY=ui
    uv run pytest -n 2 --maxschedchunk=2 -q \
        tests/ui/e2e/test_mobile_navigation.py tests/ui/e2e/test_ui_audit_screenshots.py \
        tests/ui/e2e/test_ui_page_gallery.py tests/ui/e2e/test_ui_dialog_gallery.py tests/ui/e2e/test_sync_mobile.py

Пишет PNG в UI_AUDIT_DIR (по умолчанию /tmp/ui_audit_shots).
Авторизованные SPA живут на company subdomain воркера: ui-gwN.lvh.me.
"""

from __future__ import annotations

import ast
import re
from itertools import chain
from pathlib import Path

import pytest
from playwright.async_api import Locator, Page, Route, expect

from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT, TEST_RAG_PORT
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e.ui_gallery import (
    APEX,
    CO,
    OUT,
    PRODUCT_PAGES,
    SYSTEM_FRONTEND,
    VIEWPORTS,
    capture_page,
    capture_screen,
    route_slug,
)

# (svc, url, shell_selector) — авторизованные маршруты компании текущего воркера.
ROUTES: list[tuple[str, str, str]] = [
    ("frontend", f"{CO}:9004/dashboard", "frontend-app"),
    ("frontend", f"{CO}:9004/services", "frontend-app"),
    ("frontend", f"{CO}:9004/search", "frontend-app"),
    ("frontend", f"{CO}:9004/namespaces", "frontend-app"),
    ("frontend", f"{CO}:9004/team", "frontend-app"),
    ("frontend", f"{CO}:9004/billing", "frontend-app"),
    ("frontend", f"{CO}:9004/settings", "frontend-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/notes", "networkle-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/entities", "networkle-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/graph", "networkle-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/tasks", "networkle-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/namespaces", "networkle-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/settings", "networkle-app"),
    ("flows", f"{CO}:9001/flows/example_react", "flows-app"),
    ("flows", f"{CO}:9001/flows/example_react/editor", "flows-app"),
    ("flows", f"{CO}:9001/flows/skills", "flows-app"),
    ("flows", f"{CO}:9001/flows/services", "flows-app"),
    ("rag", f"{CO}:{TEST_RAG_PORT}/rag/search", "rag-app"),
    ("rag", f"{CO}:{TEST_RAG_PORT}/rag/settings", "rag-app"),
    ("rag", f"{CO}:{TEST_RAG_PORT}/rag/namespaces/default", "rag-app"),
    ("sync", f"{CO}:9005/sync/", "sync-app"),
    ("sync", f"{CO}:9005/sync/calls/scheduled", "sync-app"),
    ("office", f"{CO}:9008/documents/recent", "office-app"),
    ("office", f"{CO}:9008/documents/", "office-app"),
    ("worktracker", f"{CO}:9021/worktracker/my", "worktracker-app"),
    ("worktracker", f"{CO}:9021/worktracker/board", "worktracker-app"),
    ("worktracker", f"{CO}:9021/worktracker/queues", "worktracker-app"),
    ("wiki", f"{CO}:9023/wiki/", "wiki-app"),
    ("wiki", f"{CO}:9023/wiki/search", "wiki-app"),
    ("stock", f"{CO}:9026/stock/products", "stock-app"),
    ("stock", f"{CO}:9026/stock/transfers", "stock-app"),
    ("stock", f"{CO}:9026/stock/locations", "stock-app"),
    ("stock", f"{CO}:9026/stock/valuation", "stock-app"),
    ("shop", f"{CO}:9027/shop/", "shop-app"),
    ("geo", f"{CO}:9028/geo/sources", "geo-app"),
    ("geo", f"{CO}:9028/geo/map-lab", "geo-app"),
    # Включаем страницы без прямой ссылки в нижней навигации на всех трёх ширинах.
    *[("frontend", f"{CO}:9004/{path}", "frontend-app") for path in (
        "access", "api-keys", "company-variables", "company-voice-providers", "embed-configs", "scheduler-tasks",
    )],
    *[("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/{path}", "networkle-app") for path in (
        "entities/new", "suggests", "access-requests", "templates", "relationship_types", "namespace_imports", "services",
    )],
    ("flows", f"{CO}:9001/flows/", "flows-app"),
    ("rag", f"{CO}:{TEST_RAG_PORT}/rag/", "rag-app"),
    ("rag", f"{CO}:{TEST_RAG_PORT}/rag/services", "rag-app"),
    ("sync", f"{CO}:9005/sync/services", "sync-app"),
    ("office", f"{CO}:9008/documents/services", "office-app"),
    ("worktracker", f"{CO}:9021/worktracker/", "worktracker-app"),
    *[("geo", f"{CO}:9028/geo/{path}", "geo-app") for path in ("", "route-lab", "addresses")],
    ("stock", f"{CO}:9026/stock/tsd", "stock-tsd-app"),
    *[("stock", f"{CO}:9026/stock/{path}", "stock-app") for path in (
        "", "locations/report", "locations/moves", "locations/packages", "locations/inventory",
        "locations/lots", "transfers/waves", "settings/warehouses", "settings/operation-types",
        "settings/decisions", "settings/storage-types", "settings/resources", "settings/putaway-rules",
        "settings/reorder-rules", "settings/routes", "settings/uoms", "valuation/journal", "valuation/batches",
    )],
]

PUBLIC_ROUTES: list[tuple[str, str, str]] = [
    ("frontend", f"{APEX}/", "frontend-app"),
    ("frontend", f"{APEX}/login", "frontend-app"),
    ("frontend", f"{APEX}/products/agents", "frontend-app"),
]

DARK_SPOT_CHECK = [
    ("frontend", f"{CO}:9004/dashboard", "frontend-app"),
    ("networkle", f"{CO}:{TEST_NETWORKLE_PORT}/networkle/notes", "networkle-app"),
    ("flows", f"{CO}:9001/flows/example_react/editor", "flows-app"),
    ("sync", f"{CO}:9005/sync/", "sync-app"),
]


def test_screen_selectors() -> None:
    """Сигнал о новом экране без селектора. Реальную видимость проверяют тесты браузера."""
    root = Path(__file__).resolve().parents[3]
    files = chain((root / "apps").glob("*/ui/**/*.ts"), (root / "core/frontend/static/lib").rglob("*.ts"))
    selectors: set[str] = set()
    for path in files:
        source = path.read_text(encoding="utf-8")
        selectors.update(re.findall(r"""(?:customElements\.define|customElement)\(\s*['"]([\w-]+-page)['"]""", source))
        # Общий тег может открываться с разными параметрами. Для строковых ключей проверяем каждый режим.
        selectors.update(re.findall(r"""register(?:Modal|BottomSheet)Kind\(\s*['"]([\w.-]+)['"]""", source))
        selectors.update(re.findall(r"""register(?:Modal|BottomSheet)Kind\(\s*[^,]+,\s*['"]([\w-]+)['"]""", source))

    covered = set(PRODUCT_PAGES.values())
    for path in (root / "tests/ui").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                covered.update(re.findall(r"[\w-]+", node.value))
                covered.add(node.value)
    assert selectors
    assert not selectors - covered, f"Нужны браузерные сценарии для {sorted(selectors - covered)}"


def test_mobile_service_inventory() -> None:
    """Новая сборка SPA требует маршрута в галерее для всех размеров экрана."""
    apps = Path(__file__).resolve().parents[3] / "apps"
    services = {entry.parents[1].name.removeprefix("provider_") for entry in apps.glob("*/ui/index.ts")}
    assert services == set(SERVICE_UI_REGISTRY)
    covered = {service for service, _, _ in ROUTES}
    assert services == covered


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize("viewport", VIEWPORTS)
async def test_ui_audit_inference(
    viewport: str,
    ui_page_system_admin: Page,
) -> None:
    """Каталог доступен только администратору системной компании."""
    await ui_page_system_admin.set_viewport_size(VIEWPORTS[viewport])
    await capture_page(ui_page_system_admin, "frontend", f"{SYSTEM_FRONTEND}/ai-router/models", "frontend-app", viewport)
    chat = ui_page_system_admin.locator('platform-flow-ui[flow-id="lara"][branch-id="console"]')
    await expect(chat).to_be_attached()
    if viewport == "mobile":
        await check_mobile_navigation(ui_page_system_admin)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize(
    "route", ROUTES, ids=[f"{svc}-{route_slug(url)}" for svc, url, _ in ROUTES]
)
@pytest.mark.usefixtures("flows_ui")
async def test_ui_audit_desktop(ui_page_system: Page, route: tuple[str, str, str]) -> None:
    svc, url, shell = route
    page = ui_page_system
    await page.set_viewport_size(VIEWPORTS["desktop"])
    await capture_page(page, svc, url, shell, "desktop")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize(
    "route", ROUTES, ids=[f"{svc}-{route_slug(url)}" for svc, url, _ in ROUTES]
)
@pytest.mark.usefixtures("flows_ui")
async def test_ui_audit_mobile(ui_mobile_page: Page, route: tuple[str, str, str]) -> None:
    svc, url, shell = route
    page = ui_mobile_page
    await capture_page(page, svc, url, shell, "mobile")
    controls = None
    if svc == "frontend" and url.endswith(("/api-keys", "/scheduler-tasks")):
        screen = page.locator("frontend-api-keys-page, frontend-scheduler-tasks-page")
        table = screen.locator(".records-table")
        await expect(table.or_(screen.locator("platform-empty-state[title]:not([loading])"))).to_be_visible()
        controls = screen.locator('page-header platform-button[slot="actions"] button, .record-controls button')
        if await table.count():
            await expect(table.locator(".record-controls button").first).to_be_visible()
    if url.endswith("/search") and svc == "frontend":
        return
    fullscreen = url.endswith(("/example_react", "/example_react/editor"))
    # The full-screen conversation and meetings calendar have their own
    # interactive toolbars. Require the exact controls for the requested route.
    toolbar = None
    if svc == "flows" and url.endswith("/example_react"):
        toolbar = ("flows-chat-page flow-ui-workspace section > header", ".agent-switch", ".tools")
    elif svc == "sync" and url.endswith("/calls/scheduled"):
        toolbar = ("platform-calendar[meetings-only] .toolbar", ".toolbar-left button", ".toolbar-right button")
    await check_mobile_navigation(page, fullscreen=fullscreen, toolbar=toolbar, controls=controls)


async def check_page_headers(page: Page) -> None:
    """Проверяем фактическую геометрию в Shadow DOM на всех маршрутах галереи."""
    headers = page.locator("page-header:visible")
    await expect(headers.first).to_be_visible()
    issues = await headers.evaluate_all("""headers => headers.flatMap(host => {
        const root = host.shadowRoot;
        const row = root.querySelector('.header').getBoundingClientRect();
        const group = root.querySelector('.actions').getBoundingClientRect();
        // page-header sizes its actions for the input device, independently of viewport width.
        const actionSize = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
        const left = root.querySelector('.header-left').getBoundingClientRect();
        const errors = [];
        const trail = root.querySelector('slot[name=breadcrumbs]').assignedElements({flatten:true})[0];
        const nav = trail?.shadowRoot?.querySelector('nav') ?? trail;
        const height = nav?.getBoundingClientRect().height;
        if (!height || height > 20.5 || !nav.textContent.trim()) errors.push(['breadcrumbs', height]);
        if (group.width > row.width / 2 + 0.5) errors.push(['budget', group.width, row.width]);
        if (group.width && (left.right > group.left + 0.5 || group.right > row.right + 0.5 ||
            Math.abs(left.y + left.height/2 - group.y - group.height/2) > 1)) errors.push('alignment');
        const controls = [...root.querySelector('slot[name=actions]').assignedElements({flatten:true}),
            root.querySelector('.more')].flatMap(el => el.matches('[role=group]')
                ? [...el.querySelectorAll('button, platform-button')] : [el]);
        for (const el of controls) {
            const button = el.matches('platform-button') ? el.shadowRoot.querySelector('button') : el;
            if (!button || !button.matches('button')) continue;
            const box = button.getBoundingClientRect();
            if (!box.width) continue;
            if (Math.abs(box.height - actionSize) > 0.5 || box.right > row.right + 1 ||
                (el.matches('[icon-only], .more') && Math.abs(box.width - actionSize) > 0.5))
                errors.push([el.outerHTML.slice(0, 70), box.width, box.height]);
        }
        return errors;
    })""")
    assert not issues, (page.url, page.viewport_size, issues)


async def check_workspace_toolbar(page: Page, toolbar: tuple[str, str, str]) -> None:
    selector, left, right = toolbar
    row = page.locator(selector)
    await expect(row).to_be_visible()
    assert await row.evaluate("""el => {
        const rect = el.getBoundingClientRect();
        return rect.left >= -1 && rect.right <= innerWidth + 1 && el.scrollWidth <= el.clientWidth + 1;
    }"""), (page.url, page.viewport_size)
    # Slotted conversation actions remain children of the workspace host.
    host = page.locator("flows-chat-page") if selector.startswith("flows-chat-page") else row
    first = host.locator(left).first
    last = host.locator(right).last
    for control in (first, last):
        await expect(control).to_be_visible()
        await expect(control).to_be_in_viewport(ratio=1)
    start, end = await first.bounding_box(), await last.bounding_box()
    assert start and end and start["x"] + start["width"] <= end["x"] + 1, (page.url, start, end)


async def check_mobile_navigation(
    page: Page, *, fullscreen: bool = False, toolbar: tuple[str, str, str] | None = None, controls: Locator | None = None,
) -> None:
    nav = page.locator("platform-bottom-nav")
    if fullscreen:
        await expect(nav).to_be_hidden()
    else:
        await expect(nav).to_be_visible()
    for width, height in ((390, 844), (320, 640), (430, 932)):
        await page.set_viewport_size({"width": width, "height": height})
        await page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), page.url
        if controls is not None:
            # Размеры шапки и таблицы пересчитываются при смене ширины через ResizeObserver.
            if width == 320:
                await capture_screen(page, OUT / "frontend" / f"{route_slug(page.url)}_narrow.png")
            await expect(controls.first).to_be_visible()
            clipped = await controls.evaluate_all("""buttons => buttons.flatMap(button => {
                const {left, right, width, height} = button.getBoundingClientRect();
                const minHeight = button.getRootNode().host?.slot === 'actions' ? 32 : 40;
                return left >= 0 && right <= innerWidth && width > 0 && height >= minHeight
                    ? [] : [{left, right, width, height, minHeight, viewport: innerWidth}];
            })""")
            assert not clipped, (page.url, width, clipped)
        if toolbar is not None:
            await check_workspace_toolbar(page, toolbar)
        if toolbar is None or await page.locator("page-header:visible").count():
            await check_page_headers(page)
        panels = page.locator(
            "frontend-company-voice-providers-page .grid:visible, "
            "platform-company-variables-panel .layout:visible, "
            ".records-table-scroll:visible, rag-namespaces-page .grid:visible"
        )
        overflow = await panels.evaluate_all("""elements => elements.flatMap(element => {
            const box = element.getBoundingClientRect();
            return element.scrollWidth > element.clientWidth + 1 || box.left < -1 || box.right > innerWidth + 1
                ? [element.className] : [];
        })""")
        assert not overflow, (page.url, width, overflow)
        if fullscreen:
            continue
        body = await page.locator(".route-body").bounding_box()
        bar = await nav.bounding_box()
        assert body and bar and body["height"] > 0 and body["y"] + body["height"] <= bar["y"] + 1, (body, bar)
        assert bar["y"] + bar["height"] <= height + 1
        issues = await nav.locator("button").evaluate_all("""buttons => buttons.flatMap(button => {
            const r = button.getBoundingClientRect();
            const root = button.getRootNode();
            const hit = root.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return r.width < 48 || r.height < 48 || r.left < 0 || r.right > innerWidth || !button.contains(hit)
                ? [button.textContent.trim()] : [];
        })""")
        assert not issues, (page.url, width, issues)
        await expect(nav.locator("button").first).to_be_visible()
        launcher = page.locator("flow-ui-drawer .launcher:visible")
        if await launcher.count():
            button = await launcher.bounding_box()
            last = await nav.locator("button").last.bounding_box()
            assert button and last
            assert last["x"] + last["width"] <= button["x"] + 1, (page.url, width, button)
            assert bar["y"] - 1 <= button["y"] <= bar["y"] + bar["height"] - button["height"] + 1


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize(
    "route", ROUTES, ids=[f"{svc}-{route_slug(url)}" for svc, url, _ in ROUTES]
)
@pytest.mark.usefixtures("flows_ui")
async def test_ui_audit_tablet(ui_page_system: Page, route: tuple[str, str, str]) -> None:
    svc, url, shell = route
    page = ui_page_system
    await page.set_viewport_size(VIEWPORTS["tablet"])
    await capture_page(page, svc, url, shell, "tablet")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize("viewport", VIEWPORTS)
@pytest.mark.parametrize(
    "route", PUBLIC_ROUTES, ids=[f"{svc}-{route_slug(url)}" for svc, url, _ in PUBLIC_ROUTES]
)
async def test_ui_audit_public(
    ui_page_system: Page, route: tuple[str, str, str], viewport: str
) -> None:
    """Публичные маршруты apex (landing/login/products)."""
    svc, url, shell = route
    page = ui_page_system
    await page.set_viewport_size(VIEWPORTS[viewport])
    await capture_page(page, svc, url, shell, viewport)
    if url == f"{APEX}/login":
        auth = page.locator("auth-modal")
        heading = auth.locator(".modal-title")
        await expect(heading).to_be_visible()
        assert await heading.evaluate(
            "el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1"
        )
        cookie = page.locator("cookie-consent-banner .panel")
        await expect(cookie).to_be_hidden()
        await auth.locator(".header-buttons button:has(platform-icon[name=close])").click()
        await expect(auth).to_be_hidden()
        await expect(page.locator("landing-page")).to_be_visible()
        await expect(cookie).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.parametrize("path", ["/", "/en", "/products/agents", "/policy", "/support"])
async def test_public_scroll_survives_mobile_toolbar(ui_page_anonymous: Page, path: str) -> None:
    """Safari меняет высоту visualViewport при сворачивании и возврате адресной строки."""
    page = ui_page_anonymous
    await page.set_viewport_size({"width": 390, "height": 844})
    await page.goto(f"{APEX}{path}", wait_until="networkidle")
    await expect(page.locator("frontend-app[landing]")).to_be_visible()
    await page.evaluate("window.scrollTo({top: 400, behavior: 'instant'})")
    await page.wait_for_function("scrollY >= 390")
    for height in (750, 844, 750, 844):
        await page.set_viewport_size({"width": 390, "height": height})
        # Дождаться именно обработки visualViewport общим контроллером.
        await page.wait_for_function(
            "h => document.documentElement.style.getPropertyValue('--app-vh') === h + 'px'",
            arg=height,
        )
        assert await page.evaluate("scrollY > 300"), (path, height)
    await page.evaluate("window.scrollTo({top: document.documentElement.scrollHeight, behavior: 'instant'})")
    settings = page.locator("landing-footer button.footer-legal-link")
    await expect(settings).to_be_in_viewport()
    await settings.click(trial=True, timeout=3_000)


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_public_snapshot_bootstrap(ui_page_anonymous: Page) -> None:
    """Вложенные элементы SEO-снимка не должны запускаться до корня приложения."""
    page = ui_page_anonymous
    await page.set_viewport_size({"width": 390, "height": 844})
    url = f"{APEX}/about"
    await page.goto(url, wait_until="networkidle")
    await expect(page.locator("landing-footer")).to_be_visible()
    snapshot = await page.evaluate("document.documentElement.getHTML({serializableShadowRoots: true})")
    assert "shadowrootmode" in snapshot

    async def serve_snapshot(route: Route) -> None:
        await route.fulfill(content_type="text/html", body=f"<!doctype html><html>{snapshot}</html>")

    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await page.route(url, serve_snapshot)
    await page.reload(wait_until="networkidle")
    await expect(page.locator("landing-header")).to_be_visible()
    await expect(page.locator("landing-footer")).to_be_visible()
    assert not errors, errors


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_mobile_landing_with_cookie_choices(ui_page_anonymous: Page) -> None:
    """Полный баннер на коротком экране не прячет действия и конец меню."""
    page = ui_page_anonymous

    async def with_choices(route: Route) -> None:
        response = await route.fetch()
        bundle = await response.json()
        bundle["analytics_configured"] = True
        await route.fulfill(response=response, json=bundle)

    await page.route("**/api/public/site-bundle*", with_choices)
    await page.emulate_media(reduced_motion="reduce")
    await page.set_viewport_size({"width": 320, "height": 640})
    await page.goto(f"{APEX}/", wait_until="networkidle")
    banner = page.locator("cookie-consent-banner .panel")
    await expect(banner.locator(".actions button")).to_have_count(3)
    actions = await page.locator("landing-hero .hero-cta-row").bounding_box()
    notice = await banner.bounding_box()
    assert actions and notice and actions["y"] + actions["height"] <= notice["y"]
    await page.locator("landing-header .burger").click()
    menu = page.locator("landing-header .mobile-menu.active")
    await menu.evaluate("el => el.scrollTop = el.scrollHeight")
    await menu.locator(".mobile-menu-footer button").last.click(trial=True, timeout=3_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_landing_actions(ui_page_anonymous: Page) -> None:
    """Поиск и оба действия доступны до ответа на баннер, в том числе после изменения ширины."""
    page = ui_page_anonymous
    await page.emulate_media(reduced_motion="reduce")
    await page.goto(f"{APEX}/", wait_until="networkidle")
    banner = page.locator("cookie-consent-banner .panel")
    await expect(banner).to_be_visible()
    hero = page.locator("landing-hero")
    (OUT / "frontend").mkdir(parents=True, exist_ok=True)
    for width, height in ((1440, 1024), (1440, 900), (1280, 720), (1024, 768), (820, 1024), (390, 844), (320, 640)):
        await page.set_viewport_size({"width": width, "height": height})
        await capture_screen(page, OUT / "frontend" / f"landing_{width}x{height}.png")
        search = await hero.locator(".search-shell").bounding_box()
        actions = await hero.locator(".hero-cta-row").bounding_box()
        notice = await banner.bounding_box()
        assert search and actions and notice
        assert search["y"] + search["height"] <= actions["y"], (width, search, actions)
        assert actions["y"] + actions["height"] <= notice["y"], (width, actions, notice)
        for selector in ("input[type=search]", "button.hero-cta", "a.hero-cta"):
            await hero.locator(selector).click(trial=True, timeout=3_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize(
    "route", DARK_SPOT_CHECK, ids=[f"{svc}-{route_slug(url)}" for svc, url, _ in DARK_SPOT_CHECK]
)
@pytest.mark.usefixtures("flows_ui")
async def test_ui_audit_dark(ui_page_system: Page, route: tuple[str, str, str]) -> None:
    """Spot-check dark theme на авторизованных маршрутах (desktop + mobile)."""
    svc, url, shell = route
    page = ui_page_system
    for tag in ("desktop", "mobile"):
        await page.set_viewport_size(VIEWPORTS[tag])
        await capture_page(page, svc, url, shell, f"dark_{tag}", theme="dark")


_WORKSPACE_PATHS = {
    "team",
    "api_keys",
    "networkle_entities",
    "networkle_tasks",
    "networkle_namespace_imports",
    "flows_skills",
    "rag_search",
    "sync",
    "documents",
    "worktracker_my",
    "worktracker_queues",
    "wiki",
    "stock_products",
    "stock_transfers",
    "shop",
    "geo_addresses",
    "geo_sources",
}


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(100)
@pytest.mark.parametrize(
    "route",
    [r for r in ROUTES if route_slug(r[1]) in _WORKSPACE_PATHS],
    ids=lambda r: route_slug(r[1]),
)
@pytest.mark.usefixtures("flows_ui")
async def test_workspace_header(ui_page_system: Page, route: tuple[str, str, str]) -> None:
    """One mounted workspace across desktop, tablet and narrow enlarged-text layouts."""
    svc, url, shell = route
    page = ui_page_system
    name = route_slug(url)
    dest = OUT / "workspaces"
    dest.mkdir(parents=True, exist_ok=True)
    await page.set_viewport_size(VIEWPORTS["desktop"])
    await capture_page(page, svc, url, shell, "desktop")
    for mode in ("desktop", "tablet", "mobile", "large"):
        if mode == "large":
            await page.set_viewport_size({"width": 320, "height": 700})
            await page.evaluate("""() => {
                const root = document.documentElement;
                root.style.fontSize = '125%';
                root.removeAttribute('data-platform-theme-lock');
                root.setAttribute('data-theme', 'dark');
            }""")
        else:
            await page.set_viewport_size(VIEWPORTS[mode])
        await capture_screen(page, dest / f"{name}_{mode}.png")
        headers = page.locator("page-header:visible")
        await expect(headers.first).to_be_visible(timeout=5000)
        for header in await headers.all():
            assert await header.evaluate("""el => {
                const row = el.shadowRoot.querySelector('.header');
                const left = row.querySelector('.header-left').getBoundingClientRect();
                const group = row.querySelector('.actions').getBoundingClientRect();
                const rect = row.getBoundingClientRect();
                return rect.left >= -1 && rect.right <= innerWidth + 1
                    && row.scrollWidth <= row.clientWidth + 1
                    && (!group.width || left.right <= group.left + 1);
            }"""), (name, mode)
            more = header.locator("button.more:visible").first
            if mode in {"large", "mobile"} and await more.count():
                await more.click(timeout=5_000)
                await expect(more).to_have_attribute("aria-expanded", "true")
                commands = header.locator(".overflow")
                await expect(commands).to_be_visible()
                await capture_screen(page, dest / f"{name}_{mode}_actions.png")
                assert await commands.evaluate("""el => {
                    const r = el.getBoundingClientRect();
                    return r.x >= -1 && r.right <= innerWidth + 1 && el.scrollWidth <= el.clientWidth + 1;
                }"""), (name, mode)
                await page.keyboard.press("Escape")
                await expect(more).to_have_attribute("aria-expanded", "false", timeout=3_000)
                await expect(more).to_be_focused()
