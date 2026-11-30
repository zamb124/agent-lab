"""Playwright E2E: управление пространствами в консоли frontend."""

from __future__ import annotations

import os
import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

os.environ.setdefault("UI_E2E_USE_LVH_ME", "1")


@pytest.mark.scenario(
    service="frontend",
    tag="namespaces",
    doc_slug="console-namespaces",
    title="Как посмотреть и создать пространство компании",
    description="**Для чего:** эта инструкция поможет администратору открыть список пространств компании в консоли и создать новое рабочее пространство.\n\n**Какие проблемы решает:** вы узнаете, где в консоли лежат пространства сотрудников и отделов, как отфильтровать личные каталоги и как добавить лёгкое пространство без CRM-шаблона.\n\n**Результат:** новое пространство видно в списке с именем, которое вы задали.",
    title_en="How to view and create a company namespace",
    description_en="**Purpose:** complete “How to view and create a company namespace” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “How to view and create a company namespace” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_console_namespaces_list_filter_and_create(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page, unique_id: str
) -> None:
    workspace_name = f"uiws_{unique_id}"
    await frontend_ui.open(ui_page_system)
    await frontend_ui.expect_shell(ui_page_system)
    await ui_page_system.goto(f"{frontend_ui.origin}/namespaces", wait_until="domcontentloaded")
    page_root = ui_page_system.locator("frontend-namespaces-page")
    await expect(page_root).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте страницу пространств",
        ui_page_system,
        screenshot_name="namespaces-page-opened",
        details="В консоли платформы откройте раздел Namespaces (Пространства) в боковом меню или перейдите по адресу /namespaces. Это нужно, чтобы увидеть реестр рабочих и личных пространств компании. На экране появится заголовок страницы и список карточек.",
        label_en="Open the namespaces page",
        details_en="In the platform console, open Namespaces in the sidebar or go to /namespaces. This shows the company registry of work and personal spaces. You should see the page title and a list of cards.",
        focus=page_root,
    )
    personal_filter = page_root.locator(".filter-tag").filter(
        has_text=re.compile("Personal|Личные|personal", re.I)
    )
    await personal_filter.click()
    await expect(personal_filter).to_have_attribute("aria-pressed", "true", timeout=15000)
    await scenario.step(
        "Отфильтруйте личные пространства",
        ui_page_system,
        screenshot_name="namespaces-filter-personal",
        details="Нажмите фильтр Personal (Личные). Так вы оставите в списке только именные каталоги сотрудников. Кнопка фильтра подсветится как активная.",
        label_en="Filter personal namespaces",
        details_en="Click the Personal filter. The list keeps only employee personal catalogs. The filter button appears pressed.",
        focus=personal_filter,
    )
    all_filter = (
        page_root.locator(".filter-tag").filter(has_text=re.compile("^All$|^Все$|all", re.I)).first
    )
    await all_filter.click()
    await expect(all_filter).to_have_attribute("aria-pressed", "true", timeout=15000)
    await scenario.step(
        "Вернитесь к полному списку",
        ui_page_system,
        screenshot_name="namespaces-filter-all",
        details="Нажмите фильтр All (Все), чтобы снова увидеть и рабочие пространства компании, и личные каталоги. Это нужно перед созданием нового workspace — иначе карточка нового пространства не появится в текущем отфильтрованном списке.",
        label_en="Return to the full list",
        details_en="Click the All filter to show company workspaces and personal catalogs again. Do this before creating a new workspace — otherwise the new card may stay hidden behind the personal-only filter.",
        focus=all_filter,
    )
    create_btn = (
        page_root.locator("page-header button, button.btn-primary")
        .filter(has_text=re.compile("Create workspace|Создать", re.I))
        .first
    )
    await create_btn.click()
    create_modal = ui_page_system.locator("frontend-namespace-create-modal")
    await expect(create_modal).to_be_visible(timeout=15000)
    await scenario.step(
        "Откройте форму создания пространства",
        ui_page_system,
        screenshot_name="namespaces-create-form",
        details="Нажмите кнопку Create workspace (Создать пространство). Откроется окно с полями имени и описания — без выбора CRM-шаблона.",
        label_en="Open the create workspace form",
        details_en="Click Create workspace. A dialog opens with name and description fields — without choosing a CRM template.",
        focus=create_modal,
    )
    name_input = create_modal.locator("platform-field").nth(0).locator("input:visible").first
    await expect(name_input).to_be_visible(timeout=15000)
    await name_input.fill(workspace_name)
    desc_input = (
        create_modal.locator("platform-field")
        .nth(1)
        .locator("textarea:visible, input:visible")
        .first
    )
    await expect(desc_input).to_be_visible(timeout=15000)
    await desc_input.fill(f"UI workspace {unique_id}")
    await create_modal.locator(".footer-actions .btn-primary").click()
    await expect(create_modal).to_be_hidden(timeout=15000)
    await expect(
        page_root.locator(".card-title, .card").filter(has_text=workspace_name)
    ).to_be_visible(timeout=30000)
    crm_link = page_root.locator("a.crm-link").first
    await expect(crm_link).to_be_visible(timeout=15000)
    await scenario.step(
        "Проверьте созданное пространство в списке",
        ui_page_system,
        screenshot_name="namespace-created-in-list",
        details="\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        label_en="Confirm the new workspace in the list",
        details_en="\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
