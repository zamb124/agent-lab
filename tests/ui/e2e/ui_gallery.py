"""Общие размеры, маршруты и проверка готовности экрана перед съёмкой."""

from __future__ import annotations

import os
import re
from io import BytesIO
from pathlib import Path

from PIL import Image
from playwright.async_api import Page, ViewportSize

from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e_worker import ui_e2e_subdomain
from tests.ui.harness import AppUI

OUT = Path(os.getenv("UI_AUDIT_DIR", "/tmp/ui_audit_shots"))
_FRONTEND = AppUI(SERVICE_UI_REGISTRY["frontend"])
UI_HOST = _FRONTEND.domain
SYSTEM_FRONTEND = _FRONTEND.company_origin("system")
CRAWL_PATH = "crawl-report"
CRAWL_PAGE = "frontend-crawl-report-page"
APEX = _FRONTEND.apex_origin
CO = f"http://{ui_e2e_subdomain()}.{UI_HOST}"

PRODUCT_PAGES = {f"products/{product}": f"product-{product}-page" for product in (
    "networkle", "memory", "documents", "geo", "linnex-agent", "shop", "stock", "sync", "wiki", "worktracker",
)}

VIEWPORTS: dict[str, ViewportSize] = {
    "desktop": {"width": 1440, "height": 1024},
    "tablet": {"width": 820, "height": 1024},
    "mobile": {"width": 390, "height": 844},
}


def route_slug(url: str) -> str:
    path = re.sub(r"^https?://[^/]+", "", url).strip("/") or "root"
    return re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_")


async def capture_screen(page: Page, path: Path) -> None:
    await page.locator("platform-empty-state[loading]:visible, .loading-container:visible").first.wait_for(
        state="hidden", timeout=20_000,
    )
    await page.locator("platform-services-launcher img:visible").evaluate_all(
        "images => Promise.all(images.map(image => image.decode()))",
    )
    await page.evaluate("document.fonts.ready")
    await page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    png = await page.screenshot(path=path, animations="disabled")
    with Image.open(BytesIO(png)) as frame:
        assert frame.convert("L").getcolors(1) is None, f"Пустой кадр {path}"


async def capture_page(page: Page, svc: str, url: str, shell: str, tag: str, theme: str | None = None) -> None:
    (OUT / svc).mkdir(parents=True, exist_ok=True)
    await page.emulate_media(reduced_motion="reduce")
    response = await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    assert response is not None and response.ok, (url, response and response.status)
    await page.locator(shell).wait_for(state="visible", timeout=20_000)
    # PlatformApp монтирует навигацию только после проверки сессии.
    # Уже первый спиннер имеет непустой shadow root.
    app = page.locator(shell)
    await app.locator("pwa-install-banner, platform-shell-page").first.wait_for(
        state="attached", timeout=20_000,
    )
    assert await app.locator("platform-shell-page").count() == 0, url
    entry = {
        f"{APEX}/": "landing-page",
        f"{APEX}/login": "login-page",
        f"{CO}:9023/wiki/": "wiki-home-page",
    }.get(url)
    if entry:
        await app.locator(entry).wait_for(state="visible", timeout=20_000)
    if url.endswith("/ai-router/models"):
        await page.locator("linnex-local-models-page").wait_for(state="visible", timeout=20_000)
    if shell == "stock-tsd-app":
        await app.locator("stock-tsd-home-page, stock-tsd-login-page").first.wait_for(state="visible")
        await app.locator("stock-tsd-home-page .center platform-spinner").first.wait_for(state="hidden")
    if url.endswith("/stock/transfers/waves"):
        await app.locator("stock-waves-page").wait_for(state="visible", timeout=20_000)
    if url.endswith("/stock/locations/lots"):
        await app.locator("stock-lots-page").wait_for(state="visible", timeout=20_000)
    if url.endswith("/services"):
        await app.locator("platform-services-page platform-services-launcher a.tile").first.wait_for(state="visible")
    # Контекстный init-script принудительно ставит light при каждой навигации,
    # поэтому тёмную тему включаем после bootstrap приложения.
    if theme == "dark":
        await page.evaluate(
            "() => { document.documentElement.setAttribute('data-theme', 'dark'); "
            + "document.documentElement.removeAttribute('data-platform-theme-lock'); }"
        )
    await page.wait_for_load_state("networkidle", timeout=15_000)
    if url == f"{CO}:{TEST_NETWORKLE_PORT}/networkle/namespace_imports":
        await app.locator("networkle-namespace-tasks-page page-header platform-button:has(platform-icon[name=refresh]) button:enabled").wait_for()
    if url == f"{CO}:9004/company-variables":
        variables = app.locator("platform-company-variables-panel")
        await variables.locator(".records-table, .empty").first.wait_for(state="visible")
        if await variables.evaluate("panel => panel.clientWidth < 768"):
            assert not await variables.locator(".records-table thead:visible").count(), url
    if url == f"{CO}:9004/access":
        picker = app.locator("frontend-access-page .pane-master")
        await picker.locator(".picker-item, platform-empty-state[icon=search]").first.wait_for(state="visible")
        detail = app.locator("frontend-access-page .pane-detail")
        if await detail.is_visible():
            assert await detail.evaluate("panel => panel.clientWidth >= 320"), url
    if url == f"{CO}:9008/documents/":
        explorer = app.locator("office-documents-explorer-page")
        files = explorer.locator(".files-area")
        empty = explorer.locator(".main-content > platform-empty-state[icon=folder]")
        await files.or_(empty).wait_for(state="visible")
        if await empty.is_visible():
            await empty.get_by_role("button").wait_for(state="visible")
            assert await empty.get_by_role("button").is_enabled(), url
            assert await empty.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), url
        else:
            assert await files.evaluate(
                """el => {
                    const row = el.parentElement;
                    const info = row.querySelector('office-file-details-panel');
                    const rect = el.getBoundingClientRect();
                    if (el.scrollWidth > el.clientWidth + 1) return false;
                    if (rect.width < Math.min(row.clientWidth, 320) - 1 || rect.height < 160) return false;
                    if (!info) return true;
                    const panel = info.getBoundingClientRect();
                    return rect.right <= panel.left + 1 || rect.bottom <= panel.top + 1;
                }"""
            ), url
    if url.endswith("/networkle/notes"):
        await app.locator(".cards-scroll .journal-day, .cards-scroll platform-empty-state[icon=book-open]").first.wait_for(
            state="visible", timeout=20_000,
        )
    if url.endswith("/networkle/graph"):
        await app.locator(".loading-overlay").first.wait_for(state="hidden", timeout=20_000)
    if url.endswith("/flows/skills"):
        await app.locator("flows-agent-skills-list .list").wait_for(state="visible", timeout=20_000)
    if url.endswith("/flows/example_react/editor"):
        await app.locator("flows-flow-canvas g.node[data-node-id]").first.wait_for(
            state="attached", timeout=20_000,
        )
    await capture_screen(page, OUT / svc / f"{route_slug(url)}_{tag}.png")
    if svc == "stock":
        empty_states = app.locator("platform-empty-state:visible:not([loading])")
        assert await empty_states.evaluate_all(
            "els => els.every(el => Boolean(el.title.trim() || el.hint.trim()))",
        ), url
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), url


async def capture_dialog(page: Page, service: str, kind: str, size: str) -> None:
    out = OUT / "dialogs" / service
    out.mkdir(parents=True, exist_ok=True)
    await capture_screen(page, out / f"{kind}_{size}.png")
