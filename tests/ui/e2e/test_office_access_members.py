"""E2E: участники и доступ к каталогу Office."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_setup_private_catalog,
    office_e2e_catalog_context_action,
    office_e2e_click_modal_button,
    office_e2e_expect_explorer,
    office_e2e_open_catalog_context_menu,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
)
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="access",
    doc_slug="catalog-access-and-members",
    title="Office: доступ и участники каталога",
    title_en="Office: catalog access and members",
    description="**Для чего:** пройти маршрут «Office: доступ и участники каталога» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: доступ и участники каталога» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: catalog access and members” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: catalog access and members” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_office_catalog_access_and_members(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    ui_page_system_member: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    ui_user_system_member: UiTestUser,
    crm_service,
    frontend_di,
) -> None:
    _ = crm_service
    member_id = ui_user_system_member.user_id
    if not isinstance(member_id, str) or member_id == "":
        raise AssertionError("ui_user_system_member.user_id required")
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="acc", di=frontend_di
    )
    catalog_id = await office_api_setup_private_catalog(
        office_client_http,
        auth_headers_system,
        unique_id,
        namespace=namespace,
        title_prefix="private-ui",
    )
    catalog_title = f"private-ui-{unique_id}"
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_expect_explorer(ui_page_system)
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await office_e2e_open_catalog_context_menu(ui_page_system, catalog_title)
    members_item = (
        ui_page_system.locator("office-catalog-context-menu button.item")
        .filter(has=ui_page_system.locator("platform-icon[name='users']"))
        .first
    )
    await members_item.click()
    members_modal = ui_page_system.locator("office-catalog-members-modal")
    await expect(members_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "Модалка участников приватного каталога",
        ui_page_system,
        label_en="Private catalog members modal",
        screenshot_name="private-catalog-members-modal",
        details="Модалка участников приватного каталога. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Private catalog members modal. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=members_modal,
    )
    search = members_modal.locator("platform-field").first
    await expect(search).to_be_visible(timeout=30000)
    await search.locator("input").first.fill("System User 2")
    candidate = members_modal.locator(".candidate-row").first
    await expect(candidate).to_be_visible(timeout=30000)
    await candidate.click()
    await office_e2e_click_modal_button(members_modal, "Закрыть", "Close")
    await expect(members_modal).to_be_hidden(timeout=30000)
    await scenario.step(
        "Участник добавлен в каталог",
        ui_page_system,
        label_en="Member added to catalog",
        screenshot_name="member-added-to-catalog",
        details="Участник добавлен в каталог. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Member added to catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=members_modal,
    )
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "Редактировать", "Edit")
    edit_modal = ui_page_system.locator("office-catalog-edit-modal")
    public_switch = edit_modal.locator("platform-switch").first
    await public_switch.click()
    await office_e2e_click_modal_button(edit_modal, "Сохранить", "Save")
    await expect(edit_modal).to_be_hidden(timeout=45000)
    await scenario.step(
        "Каталог сделан общим для компании",
        ui_page_system,
        label_en="Catalog made company-visible",
        screenshot_name="catalog-made-company-visible",
        details="Каталог сделан общим для компании. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Catalog made company-visible. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=edit_modal,
    )
    await office_e2e_open_with_namespace(
        office_ui, ui_page_system_member, unique_id, suffix="acc", di=frontend_di
    )
    await office_e2e_select_catalog(ui_page_system_member, catalog_title)
    await expect(
        ui_page_system_member.locator("office-documents-explorer-page").filter(
            has_text=catalog_title
        )
    ).to_be_visible(timeout=30000)
    await scenario.step(
        "Участник компании видит каталог",
        ui_page_system_member,
        label_en="Company member sees catalog",
        screenshot_name="company-member-sees-catalog",
        details="Участник компании видит каталог. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Company member sees catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
    _ = catalog_id
