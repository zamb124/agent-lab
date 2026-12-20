"""E2E-инструкция: полный маршрут по сервису Office (/documents)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_e2e_create_catalog_ui,
    office_e2e_create_empty_document,
    office_e2e_create_namespace_ui,
    office_e2e_expect_editor_loaded,
    office_e2e_expect_explorer,
    office_e2e_explorer,
    office_e2e_namespace_name,
    office_e2e_open,
    office_e2e_open_document_by_title,
    office_e2e_select_catalog,
    office_e2e_set_locale_ru,
    office_e2e_upload_file_ui,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_expect_ws_open
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="getting-started",
    doc_slug="documents-complete-guide",
    title="Office: полная инструкция по сервису",
    title_en="Office: complete service guide",
    description=(
        "**Для чего:** Создайте каталог, добавьте документы и откройте файл для совместной работы.\n\n"
        "**Какие проблемы решает:** рабочее пространство, каталоги, создание и загрузка документов, "
        "редактирование в браузере — каждый шаг показан на живом экране с пояснениями; не нужно "
        "искать кнопки методом тыка.\n\n"
        "**Результат:** вы умеете создавать структуру хранения, наполнять её документами и "
        "редактировать их онлайн."
    ),
    description_en=(
        "**Purpose:** Create a folder, add documents and open a file for collaboration.\n\n"
        "**Problems solved:** workspace, catalogs, document creation and upload, browser editing — "
        "every step shown on live screens with explanations; no need to hunt for buttons.\n\n"
        "**Result:** you can build the storage structure, fill it with documents and edit them "
        "online."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(360)
async def test_office_complete_service_guide(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    tmp_path: Path,
    crm_service,
) -> None:
    _ = crm_service
    namespace = office_e2e_namespace_name(unique_id, suffix="guide")
    catalog_title = f"Каталог {unique_id}"
    doc_title = f"Договор {unique_id}"
    upload_title = f"Скрин {unique_id}.png"
    await office_e2e_set_locale_ru(ui_page_system)
    await office_e2e_open(office_ui, ui_page_system)
    await sync_e2e_expect_ws_open(ui_page_system)
    await scenario.step(
        "Открыт сервис Документы",
        ui_page_system,
        label_en="Documents service opened",
        screenshot_name="documents-service-opened",
        details="Сервис «Документы» открыт: слева дерево каталогов, справа содержимое. Это центральное место работы с файлами компании.",
        details_en="The Documents service is open: catalog tree on the left, content on the right. This is the central place for working with company files.",
        focus=None,
    )
    await office_e2e_create_namespace_ui(ui_page_system, namespace)
    await scenario.step(
        "Создано рабочее пространство",
        ui_page_system,
        label_en="Workspace created",
        screenshot_name="workspace-created",
        details="Новое рабочее пространство создано — отдельная область для документов команды или проекта. Теперь в нём можно строить свою структуру каталогов.",
        details_en="A new workspace is created — a separate area for a team's or project's documents. Now you can build its own catalog structure.",
        focus=None,
    )
    await office_e2e_create_catalog_ui(ui_page_system, catalog_title)
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await scenario.step(
        "Создан каталог документов",
        ui_page_system,
        label_en="Document catalog created",
        screenshot_name="document-catalog-created",
        details="Каталог документов создан и виден в дереве — рабочая структура готова. Теперь в него можно складывать файлы.",
        details_en="The documents catalog is created and visible in the tree — the working structure is ready. Now you can put files in it.",
        focus=None,
    )
    await office_e2e_create_empty_document(ui_page_system, doc_title)
    await office_e2e_expect_editor_loaded(ui_page_system)
    await scenario.step(
        "Создан пустой документ Word",
        ui_page_system,
        label_en="Empty Word document created",
        screenshot_name="empty-word-document-created",
        details="Пустой документ Word создан и лежит в каталоге. Он открывается в полноценном редакторе прямо в браузере — ничего устанавливать не нужно.",
        details_en="An empty Word document is created and placed in the catalog. It opens in a full-featured editor right in the browser — nothing to install.",
        focus=None,
    )
    back = ui_page_system.locator("office-document-editor-page platform-button.stage-back button").first
    await back.click()
    await office_e2e_expect_explorer(ui_page_system)
    png_path = tmp_path / upload_title
    data_url = await ui_page_system.evaluate(
        "() => {\n            const c = document.createElement('canvas');\n            c.width = 1200;\n            c.height = 800;\n            const g = c.getContext('2d');\n            const grad = g.createLinearGradient(0, 0, 1200, 800);\n            grad.addColorStop(0, '#0ea5e9');\n            grad.addColorStop(1, '#6366f1');\n            g.fillStyle = grad;\n            g.fillRect(0, 0, 1200, 800);\n            g.fillStyle = '#ffffff';\n            g.beginPath();\n            g.arc(600, 300, 140, 0, Math.PI * 2);\n            g.fill();\n            g.fillStyle = '#0ea5e9';\n            g.font = 'bold 110px system-ui';\n            g.textAlign = 'center';\n            g.textBaseline = 'middle';\n            g.fillText('PNG', 600, 300);\n            g.fillStyle = '#ffffff';\n            g.font = '600 52px system-ui';\n            g.fillText('Platform Documents', 600, 560);\n            return c.toDataURL('image/png');\n        }"
    )
    png_path.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
    await office_e2e_upload_file_ui(ui_page_system, png_path)
    await expect(
        office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text=upload_title.replace(".png", ""))
        .first
    ).to_be_visible(timeout=60000)
    await scenario.step(
        "Файл загружен в каталог",
        ui_page_system,
        label_en="File uploaded to catalog",
        screenshot_name="file-uploaded-to-catalog",
        details="Файл загружен и появился в списке каталога. Загрузить можно что угодно: документы, таблицы, картинки, архивы — всё хранится в одном месте.",
        details_en="The file is uploaded and appeared in the catalog list. You can upload anything: documents, spreadsheets, pictures, archives — all stored in one place.",
        focus=office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text=upload_title.replace(".png", ""))
        .first,
    )
    await office_e2e_open_document_by_title(ui_page_system, upload_title.replace(".png", ""))
    await office_e2e_expect_editor_loaded(ui_page_system)
    viewer_img = ui_page_system.locator("platform-document-image-viewer img").first
    await expect(viewer_img).to_be_visible(timeout=60000)
    await ui_page_system.wait_for_function(
        "img => img.complete && img.naturalWidth > 0", arg=await viewer_img.element_handle()
    )
    await scenario.step(
        "Документ открыт в редакторе",
        ui_page_system,
        label_en="Document opened in editor",
        screenshot_name="document-opened-in-editor",
        details="Документ открыт в редакторе — можно печатать, форматировать и вставлять таблицы с картинками. Всё сохраняется автоматически, кнопку «Сохранить» искать не нужно.",
        details_en="The document is open in the editor — you can type, format and insert tables and pictures. Everything saves automatically, no need to look for a Save button.",
        focus=viewer_img,
    )
    await back.click()
    await office_e2e_expect_explorer(ui_page_system)
    await office_e2e_open_document_by_title(ui_page_system, doc_title)
    await office_e2e_expect_editor_loaded(ui_page_system)
    banner = ui_page_system.locator("office-integration-banner")
    if await banner.count() > 0:
        await expect(banner).to_be_visible(timeout=10000)
    await scenario.step(
        "Редактор и интеграция OnlyOffice готовы",
        ui_page_system,
        label_en="Editor and OnlyOffice integration ready",
        screenshot_name="editor-and-onlyoffice-integration-ready",
        details=(
            "**Демонстрация результата.** Редактор готов к работе, интеграция настроена. Документы "
            "открываются двойным кликом и сохраняются автоматически — можно работать.\n\n"
            "**Итог.** Теперь можно открыть рабочий файл в OnlyOffice из каталога."
        ),
        details_en=(
            "**Result demonstration.** The editor is ready, the integration configured. Documents open with a "
            "double click and save automatically — you can work.\n\n"
            "**Summary.** You can now open a file in OnlyOffice from its folder."
        ),
        focus=None,
    )
