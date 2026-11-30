"""E2E: редактор OnlyOffice и просмотр других типов файлов."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_create_empty_document,
    office_api_upload_txt,
    office_e2e_expect_editor_loaded,
    office_e2e_explorer,
    office_e2e_namespace_headers,
    office_e2e_open_document_by_title,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="editor",
    doc_slug="edit-in-onlyoffice",
    title="Office: редактирование в OnlyOffice",
    title_en="Office: edit in OnlyOffice",
    description="**Для чего:** пройти маршрут «Office: редактирование в OnlyOffice» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: редактирование в OnlyOffice» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: edit in OnlyOffice” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: edit in OnlyOffice” is complete and confirmed on the final screen.",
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
        details="Документ Word в каталоге. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Word document in catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_open_document_by_title(ui_page_system, doc_title)
    await office_e2e_expect_editor_loaded(ui_page_system)
    await scenario.step(
        "OnlyOffice редактор открыт",
        ui_page_system,
        label_en="OnlyOffice editor opened",
        screenshot_name="onlyoffice-editor-opened",
        details="OnlyOffice редактор открыт. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="OnlyOffice editor opened. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await ui_page_system.locator("office-document-editor-page button.stage-back").click()
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=30000)
    await scenario.step(
        "Возврат к списку документов",
        ui_page_system,
        label_en="Back to document list",
        screenshot_name="back-to-document-list",
        details="Возврат к списку документов. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Back to document list. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Тот же документ открыт повторно. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Same document reopened. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=ui_page_system,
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
        details="Интеграция Document Server активна. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Document Server integration active. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )


@pytest.mark.scenario(
    service="office",
    tag="editor",
    doc_slug="view-other-file-types",
    title="Office: просмотр текстовых и других файлов",
    title_en="Office: view text and other file types",
    description="**Для чего:** пройти маршрут «Office: просмотр текстовых и других файлов» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: просмотр текстовых и других файлов» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: view text and other file types” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: view text and other file types” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_view_other_file_types(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    auth_token_system: str,
    frontend_di,
) -> None:
    txt_title = f"Notes {unique_id}.txt"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="view", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="viewer"
    )
    await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=txt_title.replace(".txt", ""),
        content=b"Plain text preview for office UI e2e",
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, f"viewer-{unique_id}")
    await scenario.step(
        "Текстовый файл в каталоге",
        ui_page_system,
        label_en="Text file in catalog",
        screenshot_name="text-file-in-catalog",
        details="Текстовый файл в каталоге. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Text file in catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_open_document_by_title(ui_page_system, txt_title.replace(".txt", ""))
    await office_e2e_expect_editor_loaded(ui_page_system)
    await scenario.step(
        "Текстовый просмотрщик открыт",
        ui_page_system,
        label_en="Text viewer opened",
        screenshot_name="text-viewer-opened",
        details="Текстовый просмотрщик открыт. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Text viewer opened. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await ui_page_system.locator("office-document-editor-page button.stage-back").click()
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=30000)
    await scenario.step(
        "Возврат к проводнику",
        ui_page_system,
        label_en="Back to explorer",
        screenshot_name="back-to-explorer",
        details="Возврат к проводнику. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Back to explorer. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Список документов после просмотра. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Document list after preview. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
