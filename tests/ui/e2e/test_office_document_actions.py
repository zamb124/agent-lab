"""E2E: действия с документами — переименование, удаление, меню."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_upload_txt,
    office_e2e_delete_document,
    office_e2e_explorer,
    office_e2e_open_document_by_title,
    office_e2e_open_with_namespace,
    office_e2e_rename_document,
    office_e2e_select_catalog,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="documents",
    doc_slug="document-actions-move-rename-delete",
    title="Office: действия с документами",
    title_en="Office: document actions",
    description="**Для чего:** пройти маршрут «Office: действия с документами» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: действия с документами» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: document actions” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: document actions” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_document_actions(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    auth_token_system: str,
    frontend_di,
) -> None:
    original_title = f"Draft {unique_id}"
    renamed_title = f"Final {unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="act", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="actions"
    )
    await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=original_title,
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, f"actions-{unique_id}")
    await scenario.step(
        "Документ в каталоге",
        ui_page_system,
        label_en="Document in catalog",
        screenshot_name="document-in-catalog",
        details="Документ в каталоге. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Document in catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_open_document_by_title(ui_page_system, original_title)
    await ui_page_system.locator("office-document-editor-page button.stage-back").click()
    await scenario.step(
        "Документ открыт и закрыт",
        ui_page_system,
        label_en="Document opened and closed",
        screenshot_name="document-opened-and-closed",
        details="Документ открыт и закрыт. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Document opened and closed. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text=original_title)
        .first,
    )
    await office_e2e_rename_document(ui_page_system, original_title, renamed_title)
    await expect(
        office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text=renamed_title)
        .first
    ).to_be_visible(timeout=30000)
    await scenario.step(
        "Документ переименован",
        ui_page_system,
        label_en="Document renamed",
        screenshot_name="document-renamed",
        details="Документ переименован. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Document renamed. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text=renamed_title)
        .first,
    )
    row = ui_page_system.locator("platform-file-row").filter(has_text=renamed_title).first
    menu = row.locator("office-file-actions-menu button.trigger").first
    await menu.click()
    menu_dropdown = ui_page_system.locator("office-file-actions-menu .menu").first
    await expect(menu_dropdown).to_be_visible()
    await scenario.step(
        "Меню действий файла",
        ui_page_system,
        label_en="File actions menu",
        screenshot_name="file-actions-menu",
        details="Кнопка ⋯ в строке документа открывает меню действий: открыть, переименовать, поделиться ссылкой или удалить. Всё, что можно сделать с файлом, собрано в одном месте — не нужно искать действия по разным экранам.",
        details_en="The ⋯ button in the document row opens the actions menu: open, rename, share a link or delete. Everything you can do with a file is in one place — no need to hunt for actions across screens.",
        focus=menu_dropdown,
    )
    await ui_page_system.keyboard.press("Escape")
    await office_e2e_delete_document(ui_page_system, renamed_title)
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, f"actions-{unique_id}")
    await expect(
        office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text=renamed_title)
    ).to_have_count(0, timeout=30000)
    await scenario.step(
        "Документ удалён",
        ui_page_system,
        label_en="Document deleted",
        screenshot_name="document-deleted",
        details="Документ удалён. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Document deleted. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
