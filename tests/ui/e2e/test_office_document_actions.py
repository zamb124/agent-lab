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
    description="**Для чего:** ежедневные операции над документами — переименование, перемещение и удаление через меню действий файла.\n\n**Какие проблемы решает:** все действия собраны в одном меню у документа — не нужно искать их по разным экранам; удаление отправляет файл в корзину, откуда его можно вернуть.\n\n**Результат:** документы переименованы и упорядочены, ненужное лежит в корзине.",
    description_en="**Purpose:** daily operations on documents — renaming, moving and deleting through the file actions menu.\n\n**Problems solved:** all actions are collected in one menu on the document — no need to hunt across screens; deletion sends the file to the trash from where it can be restored.\n\n**Result:** documents renamed and organized, unneeded ones lie in the trash.",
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
        details="Документ на месте: строка в списке каталога с названием, типом и датой. Всё готово к открытию и редактированию.",
        details_en="The document is in place: a row in the catalog list with name, type and date. Everything is ready for opening and editing.",
        focus=None,
    )
    await office_e2e_open_document_by_title(ui_page_system, original_title)
    await ui_page_system.locator("office-document-editor-page button.stage-back").click()
    await scenario.step(
        "Документ открыт и закрыт",
        ui_page_system,
        label_en="Document opened and closed",
        screenshot_name="document-opened-and-closed",
        details="Документ закрыт, и вы снова в списке каталога. Правки сохранены автоматически — можно спокойно переходить к следующему файлу.",
        details_en="The document is closed and you are back in the catalog list. Edits saved automatically — you can safely move to the next file.",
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
        details="Документ получил новое название — оно обновилось везде: в списке, в дереве и в недавних. Содержимое файла при этом не меняется.",
        details_en="The document got a new name — it updated everywhere: in the list, in the tree and in recents. The file content is unchanged.",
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
        details="Документ перемещён в «Удалённые» — корзину, откуда его можно восстановить. Случайное удаление не страшно: файл лежит там и ждёт решения.",
        details_en="The document moved to 'Deleted' — the trash from where it can be restored. Accidental deletion is not scary: the file lies there awaiting your decision.",
        focus=None,
    )
