"""Employee selects one company and sees the same scope in all billing sections."""

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from core.models.identity_models import Company
from tests.ui.e2e.ui_gallery import OUT, SYSTEM_FRONTEND, capture_screen
from tests.ui.harness import ui_form_submit

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(120)]


async def _shot(page: Page, name: str) -> None:
    await capture_screen(page, OUT / "billing" / f"{name}.png")
    assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


async def _assert_scope_aligned(billing: Locator) -> None:
    panel = billing.locator(".company-panel")
    centers: list[float] = []
    for control in (
        panel.locator(".scope-label"), panel.get_by_role("combobox"), panel.locator(".scope-note"),
        panel.get_by_role("button", name="Все компании", exact=True),
    ):
        bounds = await control.bounding_box()
        assert bounds
        centers.append(bounds["y"] + bounds["height"] / 2)
    assert max(centers) - min(centers) <= 1, centers
    _ = await panel.screenshot(path=OUT / "billing" / "company-panel.png", animations="disabled")


async def test_system_billing_company_scope(
    ui_page_system_admin: Page, unique_id: str,
) -> None:
    page = ui_page_system_admin
    await page.emulate_media(reduced_motion="reduce")
    await page.set_viewport_size({"width": 1440, "height": 1024})
    company = Company(
        company_id=f"coffee_{unique_id}", name="Мастерская кофе", subdomain=f"coffee-{unique_id}",
    )
    await Company.set(company)
    try:
        _ = await page.goto(SYSTEM_FRONTEND + "/platform-billing", wait_until="domcontentloaded")
        billing = page.locator("frontend-billing-admin-page")
        picker = billing.get_by_role("combobox", name="Компания", exact=True)
        choices = page.get_by_role("listbox")
        rows = billing.locator(".records-table tbody tr")
        await expect(picker).to_have_value("Все компании")
        await expect(rows.first).to_be_visible()
        await _shot(page, "companies")
        await picker.click()
        await expect(choices.get_by_role("option").first).to_be_visible()
        await _shot(page, "directory")
        # The default list is capped. Resolve System by query even with a large directory.
        await picker.fill("system")
        await expect(choices.get_by_role("option", name="System", exact=False).first).to_be_visible()
        await picker.fill("нет-совпадений-" + unique_id)
        await expect(choices).to_contain_text("Ничего не найдено")
        await picker.press("Escape")
        await expect(picker).to_have_value("Все компании")
        await picker.click()
        await picker.fill("мастерская коф")
        option = choices.get_by_role("option").filter(has_text=company.company_id)
        await expect(option).to_be_visible()
        await _shot(page, "search")
        await picker.fill(company.subdomain or "")
        await expect(option).to_be_visible()
        await picker.press("ArrowDown")
        await picker.press("Enter")
        await expect(rows).to_have_count(1)
        await expect(rows).to_contain_text([company.company_id])
        await expect(picker).to_have_value(f"{company.name} ({company.subdomain})")
        await billing.get_by_role("button", name="Обновить", exact=True).click()
        await expect(rows).to_have_count(1)
        await expect(rows.first).to_contain_text(company.name)
        await expect(rows.get_by_role("button", name="Выйти", exact=True)).to_have_count(0)
        await _shot(page, "selected")
        await _assert_scope_aligned(billing)
        await rows.get_by_role("button", name="Войти", exact=True).click()
        access = page.locator("frontend-system-access-modal")
        await expect(access).to_contain_text(company.company_id)
        await expect(access.get_by_role("combobox")).to_have_value("Наблюдатель")
        await _shot(page, "access")
        await access.get_by_role("button", name="Отмена", exact=True).click()
        await expect(access).not_to_be_visible()
        await billing.get_by_role("tab", name="Тарифы и правила").click()
        await expect(billing.locator(".rate-editor")).to_contain_text(company.name)
        await expect(billing.get_by_text("Общие ставки", exact=True)).to_have_count(0)
        await _shot(page, "prices")
        editor = billing.locator(".rate-editor")
        await editor.get_by_role("button", name="Добавить", exact=True).click()
        await expect(editor.locator("tbody tr")).to_have_count(1)
        await picker.click()
        await picker.fill("system")
        await choices.get_by_role("option").filter(has_text="ID · system").click()
        discard = page.locator("platform-confirm-modal")
        await expect(discard).to_contain_text(company.name)
        await expect(picker).to_have_value(f"{company.name} ({company.subdomain})")
        await _shot(page, "draft")
        await discard.get_by_role("button", name="Продолжить редактирование").click()
        await expect(discard).not_to_be_visible()
        await expect(picker).to_have_attribute("aria-expanded", "false")
        await expect(picker).to_have_value(f"{company.name} ({company.subdomain})")
        await expect(editor).to_contain_text(company.name)
        await expect(editor.locator("tbody tr")).to_have_count(1)
        await editor.get_by_role("button", name="Удалить", exact=True).click()
        await expect(editor.locator("tbody tr")).to_have_count(0)
        await billing.get_by_role("tab", name="Расходы").click()
        await expect(picker).to_have_count(1)
        await expect(billing.locator(".filters").get_by_role("combobox")).to_have_count(2)
        await expect(billing.locator(".scope-note")).to_contain_text(company.company_id)
        await _shot(page, "usage")
        await billing.get_by_role("button", name="Сбросить фильтры").click()
        await expect(picker).to_have_value(f"{company.name} ({company.subdomain})")
        async with page.expect_response("**/frontend/api/platform-billing/transactions") as response:
            await billing.get_by_role("tab", name="Пополнения").click()
        found = await response.value
        assert found.status == 200 and found.request.post_data_json["company_id"] == company.company_id
        await _shot(page, "payments")
        await page.set_viewport_size({"width": 390, "height": 844})
        await billing.get_by_role("tab", name="Расходы").click()
        await _shot(page, "mobile-usage")
        await picker.click()
        await picker.fill(company.company_id)
        await expect(option).to_be_visible()
        await _shot(page, "mobile-search")
        await option.click()
        await billing.get_by_role("button", name="Все компании", exact=True).click()
        await expect(picker).to_have_value("Все компании")
        await billing.get_by_role("tab", name="Тарифы и правила").click()
        await expect(billing.get_by_text("Общие ставки", exact=True)).to_be_visible()
        await _shot(page, "mobile-global")
        await page.set_viewport_size({"width": 1440, "height": 1024})
        await billing.get_by_role("tab", name="Компании", exact=True).click()
        await picker.click()
        await picker.fill(company.company_id)
        await expect(option).to_be_visible()
        await option.click()
        await expect(rows).to_have_count(1)
        await rows.get_by_role("button", name="Грант").click()
        modal = page.locator("frontend-balance-grant-modal")
        await expect(modal).to_contain_text(company.company_id)
        amount = modal.locator("platform-field").first.locator("input")
        await amount.fill("1e5")
        await ui_form_submit(modal).click()
        await expect(modal).to_contain_text("После запятой можно указать до двух цифр")
        await amount.fill("125,80")
        await ui_form_submit(modal).click()
        confirm = page.locator("platform-confirm-modal")
        await expect(confirm).to_be_visible()
        assert await confirm.evaluate("el => Number(getComputedStyle(el).zIndex)") > await modal.evaluate(
            "el => Number(getComputedStyle(el).zIndex)"
        )
        for detail in ("125,80", company.company_id, company.name):
            await expect(confirm).to_contain_text(detail)
        await _shot(page, "grant")
        await confirm.get_by_role("button", name="Вернуться к сумме").click()
        await expect(confirm).not_to_be_visible()
        await expect(amount).to_have_value("125,80")
        unchanged = await Company.get(company.company_id)
        assert unchanged and unchanged.balance == company.balance
    finally:
        _ = await Company.delete_by_id(company.company_id)
