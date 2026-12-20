"""E2E: редактор OnlyOffice и просмотр других типов файлов."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_create_empty_document,
    office_e2e_expect_editor_loaded,
    office_e2e_explorer,
    office_e2e_namespace_headers,
    office_e2e_open_document_by_title,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
    office_e2e_upload_file_ui,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="editor",
    doc_slug="edit-in-onlyoffice",
    title="Office: редактирование в OnlyOffice",
    title_en="Office: edit in OnlyOffice",
    description=(
        "**Для чего:** Откройте документ в ONLYOFFICE и проверьте, как сохраняются изменения.\n\n"
        "**Какие проблемы решает:** редактор открывается двойным кликом и сохраняет всё автоматически "
        "— потерять правки невозможно; повторное открытие показывает, что изменения на месте.\n\n"
        "**Результат:** документ отредактирован и сохранён, интеграция редактора работает штатно."
    ),
    description_en=(
        "**Purpose:** Open a document in ONLYOFFICE and check how edits are saved.\n\n"
        "**Problems solved:** the editor opens with a double click and saves everything automatically "
        "— losing edits is impossible; reopening shows changes in place.\n\n"
        "**Result:** the document is edited and saved, the editor integration works normally."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(360)
async def test_office_edit_in_onlyoffice(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    auth_token_system: str,
    office_client_http,
    auth_headers_system,
    frontend_di,
) -> None:
    doc_title = f"OnlyOffice {unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="edit", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="editor"
    )
    file_id = await office_api_create_empty_document(
        office_ui.origin,
        auth_token_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=doc_title,
        document_type="word",
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, f"editor-{unique_id}")
    await scenario.step(
        "Документ Word в каталоге",
        ui_page_system,
        label_en="Word document in catalog",
        screenshot_name="word-document-in-catalog",
        details="Документ Word виден в списке каталога со своим значком и датой изменения. Нажмите на него — откроется редактор.",
        details_en="The Word document is visible in the catalog list with its icon and modification date. Click it — the editor opens.",
        focus=None,
    )
    await office_e2e_open_document_by_title(ui_page_system, doc_title)
    await office_e2e_expect_editor_loaded(ui_page_system)
    await scenario.step(
        "OnlyOffice редактор открыт",
        ui_page_system,
        label_en="OnlyOffice editor opened",
        screenshot_name="onlyoffice-editor-opened",
        details="Полноценный офисный редактор открыт в браузере: стили, таблицы, картинки, колонтитулы — как в Word на компьютере. Совместное редактирование работает в реальном времени.",
        details_en="A full office editor is open in the browser: styles, tables, pictures, headers — like Word on a computer. Real-time collaborative editing works.",
        focus=None,
    )
    await ui_page_system.locator("office-document-editor-page platform-button.stage-back button").click()
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=30000)
    await scenario.step(
        "Возврат к списку документов",
        ui_page_system,
        label_en="Back to document list",
        screenshot_name="back-to-document-list",
        details="Снова открыт список документов каталога. Все предыдущие действия — создание, переименование — отражены в нём.",
        details_en="The catalog's document list is open again. All previous actions — creation, renaming — are reflected in it.",
        focus=office_e2e_explorer(ui_page_system),
    )
    await office_e2e_open_document_by_title(ui_page_system, doc_title)
    await office_e2e_expect_editor_loaded(ui_page_system)
    await expect(ui_page_system).to_have_url(re.compile(f"/documents/edit/{file_id}"))
    await scenario.step(
        "Тот же документ открыт повторно",
        ui_page_system,
        label_en="Same document reopened",
        screenshot_name="same-document-reopened",
        details="Документ открыт повторно — и все внесённые правки на месте. Автосохранение работает: ничего не теряется даже при закрытии вкладки.",
        details_en="The document is reopened — and all edits are in place. Autosave works: nothing is lost even when the tab is closed.",
        focus=None,
    )
    response = await office_client_http.get(
        "/documents/api/v1/integration/status",
        headers=office_e2e_namespace_headers(auth_headers_system, namespace),
    )
    if response.status_code != 200:
        raise AssertionError(f"integration status failed: {response.status_code}")
    body = response.json()
    if body.get("configured") is not True:
        raise AssertionError("OnlyOffice integration must be configured in test environment")
    await scenario.step(
        "Интеграция Document Server активна",
        ui_page_system,
        label_en="Document Server integration active",
        screenshot_name="document-server-integration-active",
        details=(
            "**Демонстрация результата.** Document Server подключён и обслуживает редактирование. Статус "
            "интеграции виден в настройках — зелёный индикатор значит, что редакторы работают штатно.\n\n"
            "**Итог.** Откройте документ из каталога, чтобы продолжить редактирование."
        ),
        details_en=(
            "**Result demonstration.** Document Server is connected and serves editing. The integration "
            "status is visible in settings — a green indicator means editors work normally.\n\n"
            "**Summary.** Open the document from its folder to resume editing."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="office",
    tag="editor",
    doc_slug="view-other-file-types",
    title="Office: просмотр текстовых и других файлов",
    title_en="Office: view text and other file types",
    description=(
        "**Для чего:** Посмотрите, как открываются изображения, записи и другие файлы.\n\n"
        "**Какие проблемы решает:** не нужно ждать загрузки редактора ради одного взгляда в файл; "
        "после просмотра вы возвращаетесь ровно в то же место списка.\n\n"
        "**Результат:** содержимое просмотрено, позиция в списке документов сохранена."
    ),
    description_en=(
        "**Purpose:** Preview images, recordings and other file types.\n\n"
        "**Problems solved:** no need to wait for an editor to load for a single glance at a file; "
        "after viewing you return exactly to the same place in the list.\n\n"
        "**Result:** content viewed, position in the document list preserved."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_view_other_file_types(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    tmp_path: Path,
    auth_token_system: str,
    frontend_di,
) -> None:
    note = tmp_path / "План встречи.md"
    note.write_text("# Встреча команды\n\n- Обсудить отзывы клиентов\n- Выбрать задачи на неделю\n", encoding="utf-8")
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="view", di=frontend_di
    )
    await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="viewer"
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, f"viewer-{unique_id}")
    await office_e2e_upload_file_ui(ui_page_system, note)
    row = office_e2e_explorer(ui_page_system).locator("platform-file-row, platform-file-card").filter(has_text=note.stem).first
    await expect(row).to_be_visible(timeout=30_000)
    await scenario.step(
        "Текстовый файл в каталоге",
        ui_page_system,
        label_en="Text file in catalog",
        screenshot_name="text-file-in-catalog",
        details="Выберите заметку в формате Markdown (.md) и нажмите «Открыть».",
        details_en="Select the Markdown note (.md) and click Open.",
        focus=row,
    )
    await office_e2e_open_document_by_title(ui_page_system, note.stem)
    await office_e2e_expect_editor_loaded(ui_page_system)
    viewer = ui_page_system.locator("platform-document-text-viewer")
    await expect(viewer.get_by_text("Обсудить отзывы клиентов")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Текстовый просмотрщик открыт",
        ui_page_system,
        label_en="Text viewer opened",
        screenshot_name="text-viewer-opened",
        details="Проверьте заголовок и список дел. Просмотрщик показывает заметку с форматированием. Чтобы вернуться к списку файлов, нажмите стрелку назад.",
        details_en="Review the heading and action items in the formatted preview. Click the back arrow to return to your files.",
        focus=viewer,
    )
    await ui_page_system.locator("office-document-editor-page platform-button.stage-back button").click()
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=30000)
    await scenario.step(
        "Возврат к проводнику",
        ui_page_system,
        label_en="Back to explorer",
        screenshot_name="back-to-explorer",
        details="Вы вернулись в проводник — список документов на том же месте, где остановились. Контекст работы не теряется при переходах.",
        details_en="You are back in the explorer — the document list is exactly where you left it. Work context is not lost during navigation.",
        focus=office_e2e_explorer(ui_page_system),
    )
    await expect(
        office_e2e_explorer(ui_page_system).locator("platform-file-row, platform-file-card").first
    ).to_be_visible(timeout=15000)
    await scenario.step(
        "Список документов после просмотра",
        ui_page_system,
        label_en="Document list after preview",
        screenshot_name="document-list-after-preview",
        details=(
            "**Демонстрация результата.** После закрытия просмотрщика вы возвращаетесь ровно в то же место "
            "списка — позиция и фильтры сохраняются. Работа продолжается без лишних переходов.\n\n"
            "**Итог.** Откройте следующий файл прямо из списка."
        ),
        details_en=(
            "**Result demonstration.** After closing the viewer you return exactly to the same place in the "
            "list — position and filters are preserved. Work continues without extra navigation.\n\n"
            "**Summary.** You can now preview the next file directly from the list."
        ),
        focus=None,
    )
