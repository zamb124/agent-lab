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
    description=(
        "**Для чего:** Выберите сотрудников, которым нужен доступ к каталогу документов.\n\n"
        "**Какие проблемы решает:** доступ выдаётся на весь каталог сразу — не нужно приглашать "
        "коллег в каждый документ отдельно; переключение в общий режим открывает каталог всей "
        "компании одним действием.\n\n"
        "**Результат:** участники добавлены, коллега видит каталог со всем содержимым у себя."
    ),
    description_en=(
        "**Purpose:** Choose who can access a document folder.\n\n"
        "**Problems solved:** access is granted to the whole catalog at once — no need to invite "
        "colleagues to each document separately; switching to shared mode opens the catalog to the "
        "entire company in one action.\n\n"
        "**Result:** members added, the colleague sees the catalog with all its content."
    ),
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
        "Окно участников приватного каталога",
        ui_page_system,
        label_en="Private catalog members modal",
        screenshot_name="private-catalog-members-modal",
        details="В приватном каталоге список участников строго ограничен — здесь видно каждого, кто имеет доступ. Посторонний сотрудник такой каталог даже не увидит в своём дереве.",
        details_en="In a private catalog the member list is strictly limited — here you see everyone who has access. An outside employee will not even see such a catalog in their tree.",
        focus=members_modal,
    )
    search = members_modal.locator("platform-field").first
    await expect(search).to_be_visible(timeout=30000)
    await search.locator("input").first.fill("System User 2")
    candidate = members_modal.locator(".candidate-row").first
    await expect(candidate).to_be_visible(timeout=30000)
    await candidate.click()
    member_row = members_modal.locator(".member-row").filter(has_text="System User 2").first
    await expect(member_row).to_be_visible(timeout=30000)
    await scenario.step(
        "Участник добавлен в каталог",
        ui_page_system,
        label_en="Member added to catalog",
        screenshot_name="member-added-to-catalog",
        details="Участник появился в списке доступа — теперь каталог виден и ему. Права можно изменить или отозвать в любой момент этим же окном.",
        details_en="The member appeared in the access list — the catalog is now visible to them. Rights can be changed or revoked anytime in this same window.",
        focus=member_row,
    )
    await office_e2e_click_modal_button(members_modal, "Закрыть", "Close")
    await expect(members_modal).to_be_hidden(timeout=30000)
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "Редактировать", "Edit")
    edit_modal = ui_page_system.locator("office-catalog-edit-modal")
    public_switch = edit_modal.locator("platform-switch").first
    await public_switch.click()
    await scenario.step(
        "Каталог сделан общим для компании",
        ui_page_system,
        label_en="Catalog made company-visible",
        screenshot_name="catalog-made-company-visible",
        details="Каталог стал общим: его видят все сотрудники компании без индивидуальных приглашений. Подходит для регламентов, шаблонов и общих архивов.",
        details_en="The catalog became shared: every company employee sees it without individual invitations. Suitable for regulations, templates and shared archives.",
        focus=public_switch,
    )
    await office_e2e_click_modal_button(edit_modal, "Сохранить", "Save")
    await expect(edit_modal).to_be_hidden(timeout=45000)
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
        details=(
            "**Демонстрация результата.** Проверка глазами коллеги: каталог отображается у него в дереве и "
            "открывается с тем же содержимым. Совместная работа настроена — оба видите одни и те же "
            "документы.\n\n"
            "**Итог.** Участник получил доступ к общему каталогу."
        ),
        details_en=(
            "**Result demonstration.** Check through the colleague's eyes: the catalog shows in their tree "
            "and opens with the same content. Collaboration is set up — you both see the same documents.\n\n"
            "**Summary.** The member can now access the shared folder."
        ),
        focus=None,
    )
    _ = catalog_id
