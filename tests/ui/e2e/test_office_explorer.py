"""E2E: проводник документов — поиск, сортировка, представления."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_upload_txt,
    office_e2e_explorer,
    office_e2e_open_with_namespace,
    office_e2e_refresh_documents,
    office_e2e_search_documents,
    office_e2e_select_catalog,
    office_e2e_set_view_mode,
    office_e2e_toolbar,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="explorer",
    doc_slug="explorer-search-and-organize",
    title="Office: проводник — поиск и организация",
    title_en="Office: explorer search and organize",
    description="**Для чего:** пройти маршрут «Office: проводник — поиск и организация» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: проводник — поиск и организация» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: explorer search and organize” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: explorer search and organize” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_explorer_search_and_organize(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    auth_token_system: str,
    frontend_di,
) -> None:
    alpha_title = f"Alpha {unique_id}"
    beta_title = f"Beta {unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="exp", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="explorer"
    )
    await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=alpha_title,
    )
    await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=beta_title,
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=30000)
    await office_e2e_select_catalog(ui_page_system, f"explorer-{unique_id}")
    await scenario.step(
        "Список документов в каталоге",
        ui_page_system,
        label_en="Documents listed in catalog",
        screenshot_name="documents-listed-in-catalog",
        details="Список документов в каталоге. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Documents listed in catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=office_e2e_explorer(ui_page_system),
    )
    await office_e2e_set_view_mode(ui_page_system, "grid")
    await expect(ui_page_system.locator("platform-file-card").first).to_be_visible(timeout=15000)
    await office_e2e_set_view_mode(ui_page_system, "list")
    await expect(ui_page_system.locator("platform-file-row").first).to_be_visible(timeout=15000)
    await scenario.step(
        "Переключение списка и сетки",
        ui_page_system,
        label_en="List and grid toggle",
        screenshot_name="list-and-grid-toggle",
        details="Переключение списка и сетки. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="List and grid toggle. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=ui_page_system.locator("platform-file-row").first,
    )
    await office_e2e_search_documents(ui_page_system, "Alpha")
    await expect(
        office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text="Alpha")
        .first
    ).to_be_visible(timeout=15000)
    await scenario.step(
        "Поиск по названию",
        ui_page_system,
        label_en="Search by name",
        screenshot_name="search-by-name",
        details="Поиск по названию. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Search by name. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=office_e2e_explorer(ui_page_system)
        .locator("platform-file-row, platform-file-card")
        .filter(has_text="Alpha")
        .first,
    )
    row = ui_page_system.locator("platform-file-row").filter(has_text=alpha_title).first
    await row.click()
    details = office_e2e_explorer(ui_page_system).locator("office-file-details-panel")
    await expect(details).to_be_visible(timeout=15000)
    await scenario.step(
        "Панель сведений о файле",
        ui_page_system,
        label_en="File details panel",
        screenshot_name="file-details-panel",
        details="Панель сведений о файле. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="File details panel. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=details,
    )
    star_btn = details.get_by_role("button", name="В избранное")
    await star_btn.click()
    await scenario.step(
        "Документ добавлен в избранное",
        ui_page_system,
        label_en="Document starred",
        screenshot_name="document-starred",
        details="Документ добавлен в избранное. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Document starred. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=star_btn,
    )
    await office_e2e_refresh_documents(ui_page_system)
    await expect(ui_page_system.locator("platform-file-row").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Список обновлён",
        ui_page_system,
        label_en="List refreshed",
        screenshot_name="list-refreshed",
        details="Список обновлён. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="List refreshed. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )


@pytest.mark.scenario(
    service="office",
    tag="explorer",
    doc_slug="explorer-nested-catalog-row",
    title="Office: подкаталог в таблице проводника",
    title_en="Office: nested catalog in explorer table",
    description="**Для чего:** пройти маршрут «Office: подкаталог в таблице проводника» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: подкаталог в таблице проводника» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: nested catalog in explorer table” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: nested catalog in explorer table” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_explorer_nested_catalog_in_table(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    auth_token_system: str,
    frontend_di,
) -> None:
    nested_title = f"nested-{unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="ncat", di=frontend_di
    )
    parent_catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="explorer"
    )
    await office_api_create_catalog(
        office_ui.origin,
        auth_token_system,
        unique_id,
        namespace=namespace,
        title_prefix="nested",
        parent_catalog_id=parent_catalog_id,
    )
    await ui_page_system.set_viewport_size({"width": 1440, "height": 1024})
    await ui_page_system.reload(wait_until="domcontentloaded")
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=30000)
    await office_e2e_select_catalog(ui_page_system, f"explorer-{unique_id}")
    explorer = office_e2e_explorer(ui_page_system)
    await expect(explorer.locator(".folder-row")).to_have_count(0)
    catalog_row = explorer.locator("platform-file-table platform-file-row").filter(
        has_text=nested_title
    )
    await expect(catalog_row).to_be_visible(timeout=15000)
    await scenario.step(
        "Подкаталог в таблице как строка файла",
        ui_page_system,
        label_en="Nested catalog as file row",
        screenshot_name="nested-catalog-as-file-row",
        details="Подкаталог в таблице как строка файла. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Nested catalog as file row. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=catalog_row,
    )
    await scenario.step(
        "Проверьте исходный экран",
        ui_page_system,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await catalog_row.click()
    details = explorer.locator("office-file-details-panel")
    await expect(details).to_contain_text(nested_title, timeout=15000)
    await scenario.step(
        "Сведения выбранного каталога",
        ui_page_system,
        label_en="Selected catalog details",
        screenshot_name="selected-catalog-details",
        details="Сведения выбранного каталога. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Selected catalog details. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=details,
    )
    await office_e2e_set_view_mode(ui_page_system, "grid")
    await expect(
        explorer.locator("platform-file-card").filter(has_text=nested_title)
    ).to_be_visible(timeout=15000)
    await ui_page_system.set_viewport_size({"width": 390, "height": 844})
    await expect(
        explorer.locator("platform-file-card").filter(has_text=nested_title)
    ).to_be_visible(timeout=15000)
    await ui_page_system.set_viewport_size({"width": 1440, "height": 1024})
    await office_e2e_set_view_mode(ui_page_system, "list")
    catalog_row = explorer.locator("platform-file-table platform-file-row").filter(
        has_text=nested_title
    )
    await expect(catalog_row).to_be_visible(timeout=15000)
    await catalog_row.dblclick()
    await expect(office_e2e_toolbar(ui_page_system).locator(".crumb.current")).to_have_text(
        nested_title, timeout=15000
    )
    await scenario.step(
        "Двойной клик открывает подкаталог",
        ui_page_system,
        label_en="Double-click opens nested catalog",
        screenshot_name="double-click-opens-nested-catalog",
        details="Двойной клик открывает подкаталог. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Double-click opens nested catalog. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
