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
    description="**Для чего:** пройти маршрут «Office: полная инструкция по сервису» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: полная инструкция по сервису» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: complete service guide” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: complete service guide” is complete and confirmed on the final screen.",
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
        details="Открыт сервис Документы. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Documents service opened. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_create_namespace_ui(ui_page_system, namespace)
    await scenario.step(
        "Создано рабочее пространство",
        ui_page_system,
        label_en="Workspace created",
        screenshot_name="workspace-created",
        details="Создано рабочее пространство. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Workspace created. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_create_catalog_ui(ui_page_system, catalog_title)
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await scenario.step(
        "Создан каталог документов",
        ui_page_system,
        label_en="Document catalog created",
        screenshot_name="document-catalog-created",
        details="Создан каталог документов. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Document catalog created. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_create_empty_document(ui_page_system, doc_title)
    await office_e2e_expect_editor_loaded(ui_page_system)
    await scenario.step(
        "Создан пустой документ Word",
        ui_page_system,
        label_en="Empty Word document created",
        screenshot_name="empty-word-document-created",
        details="Создан пустой документ Word. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Empty Word document created. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    back = ui_page_system.locator("office-document-editor-page button.stage-back").first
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
        details="Файл загружен в каталог. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="File uploaded to catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Документ открыт в редакторе. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Document opened in editor. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Редактор и интеграция OnlyOffice готовы. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Editor and OnlyOffice integration ready. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
