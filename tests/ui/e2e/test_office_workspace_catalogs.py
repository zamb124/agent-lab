"""E2E: пространство и каталоги Office."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_e2e_catalog_context_action,
    office_e2e_click_modal_button,
    office_e2e_create_catalog_ui,
    office_e2e_create_subcatalog_ui,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
    office_e2e_tree,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_select_namespace
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="catalogs",
    doc_slug="workspace-and-catalogs",
    timeout_seconds=120,
    title="Office: пространство и каталоги",
    title_en="Office: workspace and catalogs",
    description="**Для чего:** пройти маршрут «Office: пространство и каталоги» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: пространство и каталоги» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: workspace and catalogs” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: workspace and catalogs” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_workspace_and_catalogs(
    scenario: ScenarioRecorder, office_ui: AppUI, ui_page_system: Page, unique_id: str, frontend_di
) -> None:
    root_title = f"Корень {unique_id}"
    child_title = f"Подкаталог {unique_id}"
    renamed_title = f"Архив {unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="cat", di=frontend_di
    )
    await scenario.step(
        "Выбрано рабочее пространство",
        ui_page_system,
        label_en="Workspace selected",
        screenshot_name="workspace-selected",
        details="Выбрано рабочее пространство. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Workspace selected. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_create_catalog_ui(ui_page_system, root_title)
    await office_e2e_select_catalog(ui_page_system, root_title)
    await scenario.step(
        "Создан корневой каталог",
        ui_page_system,
        label_en="Root catalog created",
        screenshot_name="root-catalog-created",
        details="Создан корневой каталог. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Root catalog created. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_create_subcatalog_ui(ui_page_system, root_title, child_title)
    await scenario.step(
        "Создан вложенный каталог",
        ui_page_system,
        label_en="Nested catalog created",
        screenshot_name="nested-catalog-created",
        details="Создан вложенный каталог. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Nested catalog created. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_catalog_context_action(ui_page_system, child_title, "Редактировать", "Edit")
    edit_modal = ui_page_system.locator("office-catalog-edit-modal")
    await expect(edit_modal).to_be_visible(timeout=30000)
    await edit_modal.locator("input.field-pill-input").first.fill(renamed_title)
    await office_e2e_click_modal_button(edit_modal, "Сохранить", "Save")
    await expect(edit_modal).to_be_hidden(timeout=45000)
    await scenario.step(
        "Каталог переименован",
        ui_page_system,
        label_en="Catalog renamed",
        screenshot_name="catalog-renamed",
        details="Каталог переименован. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Catalog renamed. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=edit_modal,
    )
    await office_e2e_select_catalog(ui_page_system, renamed_title)
    crumbs = ui_page_system.locator("office-file-toolbar .crumb")
    await expect(crumbs.first).to_be_visible(timeout=15000)
    await sync_e2e_select_namespace(ui_page_system, namespace)
    await expect(office_e2e_tree(ui_page_system)).to_be_visible(timeout=15000)
    await scenario.step(
        "Дерево каталогов и breadcrumbs",
        ui_page_system,
        label_en="Catalog tree and breadcrumbs",
        screenshot_name="catalog-tree-and-breadcrumbs",
        details="Дерево каталогов и breadcrumbs. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Catalog tree and breadcrumbs. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
