"""Публичная страница Router, ключи приложения и настройка провайдеров компании."""

from __future__ import annotations

import re

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, expect

from tests.fixtures.auth import Principal
from tests.router.application import KEYS, policy

from tests.ui.harness import AppUI, ui_set_platform_field


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_custom_provider_task_fields(frontend_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(f"{frontend_ui.origin}/settings", wait_until="domcontentloaded")
    settings = page.locator("frontend-settings-page")
    await expect(settings.locator(".info-grid")).to_be_visible(timeout=30000)
    cookies = page.locator("cookie-consent-banner .cosmic-btn--primary")
    if await cookies.is_visible():
        await cookies.click()
    await settings.locator("button.tab").nth(1).click()
    await expect(settings.locator(".capability-card").first).to_be_visible(timeout=30000)
    await settings.get_by_text(re.compile("Добавить провайдера|Add provider", re.I)).first.click()
    modal = page.locator("frontend-ai-custom-provider-modal")
    await expect(modal).to_be_visible(timeout=15000)
    switches = modal.locator(".caps-grid platform-switch button")
    await expect(switches).to_have_count(11)
    models = modal.locator(".form-row-2").last.locator("platform-field")
    await switches.first.click()
    await switches.last.click()
    await expect(models).to_have_count(2)
    await ui_set_platform_field(models.first, "chat-local")
    await ui_set_platform_field(models.last, "speech-local")
    await switches.first.click()
    await expect(models).to_have_count(1)
    await expect(models.first.locator("input:visible")).to_have_value("speech-local")
    await page.set_viewport_size({"width": 390, "height": 844})
    await switches.first.click()
    await expect(models).to_have_count(2)
    await expect(models.last.locator("input:visible")).to_have_value("chat-local")
    await expect(modal.locator("details summary")).to_be_visible()
    assert await modal.locator(".form-grid").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
@pytest.mark.parametrize(("mode", "width"), [("byok", 390), ("managed", 1280)])
async def test_router_console_key_lifecycle(
    frontend_ui: AppUI, ui_page_system: Page, unique_id: str, mode: str, width: int,
    frontend_client: AsyncClient, _primary_workspace: Principal,
) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    await page.set_viewport_size({"width": width, "height": 844})
    _ = await page.goto(f"{frontend_ui.origin}/api-keys", wait_until="domcontentloaded")
    keys = page.locator("frontend-api-keys-page")
    await expect(keys).to_be_visible(timeout=30_000)
    cookies = page.locator("cookie-consent-banner .cosmic-btn--primary")
    if await cookies.is_visible():
        await cookies.click()
    await keys.locator("page-header platform-button[icon=plus]").click()
    modal = page.locator("frontend-create-api-key-modal")
    await expect(modal).to_be_visible()
    name = f"router-{mode}-{unique_id}"
    await modal.locator("platform-field").first.locator("input:visible").fill(name)
    await modal.locator("[data-field=mode] input:visible").click()
    await page.locator(f'[data-enum-value="{mode}"]:visible').click()
    # The isolated UI stack publishes no routes. The picker must not create
    # grants from arbitrary IDs. Use a pre-existing key to exercise its lifecycle.
    await expect(modal.locator("[data-state=no-models]")).to_be_visible()
    await expect(modal.locator(".form-footer platform-button[variant=primary] button")).to_be_disabled()
    await expect(modal.locator("[data-field=limit]")).to_have_count(int(mode == "managed"))
    await modal.locator(".form-footer platform-button[variant=ghost]").click()
    confirm = page.locator("platform-confirm-modal .confirm-actions button")
    await confirm.last.click()
    await expect(modal).to_have_count(0)
    grant = {**policy(mode), "project_id": name, "grants": {"test/Chat": ["chat/completions"]}}
    if mode == "managed":
        grant["daily_limit_rub"] = "12.75"
    issued = await frontend_client.post(KEYS, headers=_primary_workspace.headers, json={
        "name": name, "scopes": ["router:invoke"], "router_policy": grant,
    })
    assert issued.status_code == 200
    banner = keys.locator(".secret-banner")
    _ = await page.reload(wait_until="domcontentloaded")
    row = keys.locator("tbody tr").filter(has_text=name)
    await expect(row).to_be_visible(timeout=30_000)
    await expect(banner).to_have_count(0)
    _ = await page.goto(f"{frontend_ui.origin}/ai-router/projects", wait_until="domcontentloaded")
    project = keys.locator(f'[data-project="{name}"]')
    await expect(project).to_be_visible(timeout=30_000)
    await project.locator("[data-action=activity]").click()
    activity = keys.locator(".activity")
    await expect(activity.locator("[role=status]")).to_be_visible(timeout=15_000)
    await expect(activity.locator("[role=alert]")).to_have_count(0)
    await project.locator("[data-action=activity]").click()
    await expect(activity).to_have_count(0)
    await project.locator("[data-action=limits]").click()
    editor = page.locator("frontend-router-project-limits-modal")
    quota = editor.locator("[data-field=quota] input:visible")
    cap = editor.locator("[data-field=cap] input:visible")
    save = editor.locator(".form-footer platform-button[variant=primary]")
    await quota.fill("70")
    await cap.fill("15,99")
    await save.click()
    await expect(editor).to_have_count(0, timeout=15_000)
    await expect(project).to_contain_text("70 / 70")
    await expect(project).to_contain_text(re.compile(r"15[,.]99"))
    await keys.locator('nav a[href="/ai-router/keys"]').click()
    await expect(row).to_be_visible()
    await row.locator("summary").click()
    await expect(row).to_contain_text("test/Chat")
    await expect(row).to_contain_text("chat/completions")
    if mode == "managed":
        await expect(row).to_contain_text(re.compile(r"12[,.]75"))
    await row.locator("button.btn-danger").click()
    await page.locator("platform-confirm-modal .confirm-actions button").last.click()
    await expect(row).to_have_count(0, timeout=15_000)
    _ = await page.reload(wait_until="domcontentloaded")
    await keys.locator('nav a[href="/ai-router/projects"]').click()
    await expect(project).to_contain_text("70 / 70", timeout=30_000)
    await project.locator("[data-action=limits]").click()
    await expect(quota).to_have_value("70")
    await quota.fill("")
    await cap.fill("")
    await save.click()
    await expect(editor).to_have_count(0, timeout=15_000)
    await expect(project).not_to_contain_text("70 / 70")
    await expect(project).not_to_contain_text(re.compile(r"15[,.]99"))


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_router_public_access(frontend_ui: AppUI, ui_page_anonymous: Page) -> None:
    page = ui_page_anonymous
    await page.set_viewport_size({"width": 390, "height": 844})
    _ = await page.goto(f"{frontend_ui.origin}/products/ai-router", wait_until="domcontentloaded")
    product = page.locator("product-ai-router-page")
    await expect(product.locator(".intro h1")).to_be_visible(timeout=30_000)
    cookies = page.locator("cookie-consent-banner .cosmic-btn--primary")
    if await cookies.is_visible():
        await cookies.click()
    payer = product.locator(".intro .switch platform-button")
    await expect(payer.first).to_have_attribute("aria-pressed", "true")
    await expect(product.locator(".explain")).to_contain_text("0")
    await payer.last.click()
    await expect(product.locator(".explain")).to_contain_text("Managed")
    await payer.first.click()
    for index, cached, price in ((0, 0, "10"), (1, 10, "6.25"), (2, 16, "4")):
        await product.locator(".cache .switch platform-button").nth(index).click()
        await expect(product.locator(".segments .read")).to_have_count(cached)
        amount = await product.locator(".price strong").inner_text()
        assert float(re.sub(r"[^0-9.,]", "", amount).replace(",", ".")) == float(price)
    assert await product.evaluate("(el) => el.scrollWidth <= window.innerWidth + 1")
    await product.locator(".open-console").click()
    login = page.locator("auth-modal")
    await expect(login).to_be_visible()
    await expect(login).to_have_js_property("returnPath", "/ai-router")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_router_workspace(frontend_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/products/ai-router", wait_until="domcontentloaded")
    entry = page.locator("product-ai-router-page .open-console")
    await expect(entry).to_be_visible(timeout=30_000)
    cookies = page.locator("cookie-consent-banner .cosmic-btn--primary")
    if await cookies.is_visible():
        await cookies.click()
    await entry.click()
    screen = page.locator("frontend-api-keys-page[section=ai-router]")
    await expect(screen).to_be_visible(timeout=30_000)
    await screen.locator('nav a[href="/ai-router/catalog"]').click()
    catalog = page.locator("frontend-api-keys-page[section=ai-router-catalog]")
    await expect(catalog.locator(".catalog")).to_be_visible()
    await catalog.locator('nav a[href="/ai-router/keys"]').click()
    modes = page.locator("frontend-api-keys-page[section=ai-router-keys] .key-modes")
    await expect(modes.locator("article")).to_have_count(2)
    await expect(modes.locator("a[href='/billing']")).to_be_visible()
    for mode in ("byok", "managed"):
        await modes.locator(f'[data-mode="{mode}"] button').click()
        modal = page.locator("frontend-create-api-key-modal")
        await expect(modal).to_be_visible()
        await expect(modal.locator("[data-field=mode]")).to_have_count(0)
        await expect(modal.locator("[data-field=limit]")).to_have_count(int(mode == "managed"))
        await modal.locator(".form-footer platform-button[variant=ghost]").click()
        await expect(modal).to_have_count(0)
    await modes.locator("a[href='/ai-router/providers']").click()
    providers = page.locator("company-ai-providers[router-page]")
    await expect(providers.locator(".capability-card").first).to_be_visible(timeout=30_000)
    await expect(page).to_have_url(re.compile(r"/ai-router/providers$"))
    _ = await page.reload()
    await expect(providers.locator(".capability-card").first).to_be_visible(timeout=30_000)
    await providers.locator('a[href="/ai-router"]').click()
    await expect(screen).to_be_visible(timeout=30_000)
    _ = await page.go_back()
    await expect(providers).to_be_visible(timeout=30_000)
    _ = await page.goto(f"{frontend_ui.origin}/ai-router/providers?capability=llm_chat", wait_until="domcontentloaded")
    task = providers.locator(".focused-task")
    await expect(task.locator(".capability-card")).to_be_visible(timeout=30_000)
    await expect(providers.locator(".capability-card")).to_have_count(1)
    await task.locator(".header > platform-button").first.click()
    custom = page.locator("frontend-ai-custom-provider-modal")
    await expect(custom).to_be_visible()
    await expect(custom).to_have_js_property("_capabilities", ["llm_chat"])
    await expect(custom.locator(".caps-grid platform-switch[checked]")).to_have_count(1)
