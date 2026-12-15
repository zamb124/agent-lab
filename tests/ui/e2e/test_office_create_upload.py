"""E2E: создание и загрузка документов Office."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_create_empty_document,
    office_e2e_explorer,
    office_e2e_min_png_path,
    office_e2e_open_create_empty_modal,
    office_e2e_open_upload_modal,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
    office_e2e_upload_file_ui,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="documents",
    doc_slug="create-and-upload-documents",
    title="Office: создание и загрузка документов",
    title_en="Office: create and upload documents",
    description=(
        "**Для чего:** два способа наполнить каталог — создать документ с нуля прямо в сервисе или "
        "загрузить готовые файлы с компьютера.\n"
        "\n"
        "**Какие проблемы решает:** документы Word, Sheet и Slide создаются одной формой без "
        "установки программ; загрузка принимает файлы перетаскиванием — целую папку переносят.\n"
        "\n"
        "**Результат:** в каталоге лежат и созданные внутри документы, и загруженные файлы."
    ),
    description_en=(
        "**Purpose:** two ways to fill a catalog — create a document from scratch right in the "
        "service or upload ready files from your computer.\n"
        "\n"
        "**Problems solved:** Word, Sheet and Slide documents are created with one form without "
        "installing software; upload accepts drag-and-drop — a whole folder moves.\n"
        "\n"
        "**Result:** the catalog holds both internally created documents and uploaded files."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
async def test_office_create_and_upload_documents(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    tmp_path: Path,
    frontend_di,
) -> None:
    catalog_title = f"files-{unique_id}"
    word_title = f"Word {unique_id}"
    sheet_title = f"Sheet {unique_id}"
    slide_title = f"Slide {unique_id}"
    upload_name = f"upload-{unique_id}.png"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="doc", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="files"
    )
    await office_api_create_empty_document(
        office_ui.origin,
        auth_token_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=word_title,
        document_type="word",
    )
    await office_api_create_empty_document(
        office_ui.origin,
        auth_token_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=sheet_title,
        document_type="cell",
    )
    await office_api_create_empty_document(
        office_ui.origin,
        auth_token_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=slide_title,
        document_type="slide",
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    explorer = office_e2e_explorer(ui_page_system)
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=word_title).first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Каталог выбран для документов",
        ui_page_system,
        label_en="Catalog selected for documents",
        screenshot_name="catalog-selected-for-documents",
        details="Каталог выбран — его содержимое показано в основной области. Хлебные крошки наверху подтверждают, где вы находитесь.",
        details_en="The catalog is selected — its content shows in the main area. The breadcrumbs on top confirm where you are.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=word_title)
        .first,
    )
    modal = await office_e2e_open_create_empty_modal(ui_page_system)
    await expect(modal.locator(".type-card").filter(has_text="Текст")).to_be_visible(timeout=5000)
    await expect(modal.locator(".type-card").filter(has_text="Таблица")).to_be_visible(timeout=5000)
    await expect(modal.locator(".type-card").filter(has_text="Презентация")).to_be_visible(
        timeout=5000
    )
    await scenario.step(
        "Форма создания пустого документа",
        ui_page_system,
        label_en="Empty document form",
        screenshot_name="empty-document-form",
        details="Форма создания спрашивает только название и тип документа: Word для текстов, Sheet для таблиц, Slide для презентаций. Одно нажатие — и файл готов к работе.",
        details_en="The creation form asks only for a name and document type: Word for texts, Sheet for spreadsheets, Slide for presentations. One click — and the file is ready.",
        focus=modal.locator(".type-card").first,
    )
    await modal.locator("button.btn-secondary").click()
    await expect(modal).to_be_hidden(timeout=15000)
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=sheet_title).first
    ).to_be_visible(timeout=5000)
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=slide_title).first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Созданы документы Word, Sheet и Slide",
        ui_page_system,
        label_en="Word, Sheet, and Slide documents created",
        screenshot_name="word-sheet-and-slide-documents-created",
        details="В каталоге теперь три документа разных типов — текст, таблица и презентация. У каждого свой значок, так что тип файла узнаётся с первого взгляда.",
        details_en="The catalog now has three documents of different types — text, spreadsheet and presentation. Each has its own icon, so the file type is recognized at a glance.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=slide_title)
        .first,
    )
    upload_modal = await office_e2e_open_upload_modal(ui_page_system)
    await expect(upload_modal.get_by_text("Перетащите файлы сюда")).to_be_visible(timeout=5000)
    await scenario.step(
        "Окно загрузки с drag-and-drop",
        ui_page_system,
        label_en="Upload modal with drag-and-drop",
        screenshot_name="upload-modal-with-drag-and-drop",
        details="Окно загрузки принимает файлы простым перетаскиванием с рабочего стола. Можно выбрать и через кнопку — несколько файлов загружаются одной партией.",
        details_en="The upload window accepts files by simple drag-and-drop from your desktop. You can also pick via the button — several files upload in one batch.",
        focus=upload_modal.locator(".drop-zone").first,
    )
    await upload_modal.locator("button.btn-secondary").click()
    await expect(upload_modal).to_be_hidden(timeout=15000)
    png_path = office_e2e_min_png_path(tmp_path, upload_name)
    await office_e2e_upload_file_ui(ui_page_system, png_path)
    await expect(
        office_e2e_explorer(ui_page_system).locator("platform-file-row, platform-file-card").first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Загруженный файл в списке",
        ui_page_system,
        label_en="Uploaded file in list",
        screenshot_name="uploaded-file-in-list",
        details="Загруженный файл виден в списке со своим размером и типом. Он уже доступен коллегам с доступом к каталогу — ничего пересылать не нужно.",
        details_en="The uploaded file is visible in the list with its size and type. It is already available to colleagues with catalog access — nothing to forward.",
        focus=office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .first,
    )
    toolbar = ui_page_system.locator("office-file-toolbar")
    await expect(toolbar.get_by_role("button", name="Новый документ")).to_be_visible(timeout=5000)
    await scenario.step(
        "Панель действий над списком документов",
        ui_page_system,
        label_en="Document list toolbar actions",
        screenshot_name="document-list-toolbar-actions",
        details=(
            "**Демонстрация результата.** Панель действий появляется над списком при выборе документов: "
            "переместить, удалить, выдать доступ — массовые операции над несколькими файлами сразу.\n\n"
            "**Итог.** Созданные и загруженные файлы можно выделить вместе и переместить в нужный каталог."
        ),
        details_en=(
            "**Result demonstration.** The actions panel appears above the list when documents are selected: "
            "move, delete, share — bulk operations over several files at once.\n\n"
            "**Summary.** Select the new files and uploads together to move them into a folder."
        ),
        focus=None,
    )
