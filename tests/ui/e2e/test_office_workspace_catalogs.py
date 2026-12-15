"""E2E: пространство и каталоги Office."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_e2e_catalog_context_action,
    office_e2e_catalog_row,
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
    description=(
        "**Для чего:** Выберите рабочее пространство и создайте папки для документов проекта.\n\n"
        "**Какие проблемы решает:** пространство отделяет документы проекта или команды от остальных; "
        "дерево каталогов и цепочка пути дают обзор всей структуры — видно, где вы находитесь и что к "
        "чему относится.\n\n"
        "**Результат:** иерархия каталогов построена и готова к наполнению документами."
    ),
    description_en=(
        "**Purpose:** Choose a workspace and set up folders for project documents.\n\n"
        "**Problems solved:** the workspace separates a project's or team's documents from the rest; "
        "the catalog tree and breadcrumb path give an overview of the whole structure — you see where "
        "you are and what belongs where.\n\n"
        "**Result:** the catalog hierarchy is built and ready for documents."
    ),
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
        details="Рабочее пространство выбрано — его документы и каталоги показаны в проводнике. У каждого пространства своя структура и свои участники.",
        details_en="The workspace is selected — its documents and catalogs show in the explorer. Each workspace has its own structure and members.",
        focus=None,
    )
    await office_e2e_create_catalog_ui(ui_page_system, root_title)
    await office_e2e_select_catalog(ui_page_system, root_title)
    await scenario.step(
        "Создан корневой каталог",
        ui_page_system,
        label_en="Root catalog created",
        screenshot_name="root-catalog-created",
        details="Новый каталог появился в дереве слева и в общем списке. Теперь в него можно складывать документы и создавать вложенные папки — структура хранения готова.",
        details_en="The new catalog appeared in the tree on the left and in the general list. Now you can put documents in it and create nested folders — the storage structure is ready.",
        focus=None,
    )
    await office_e2e_create_subcatalog_ui(ui_page_system, root_title, child_title)
    await scenario.step(
        "Создан вложенный каталог",
        ui_page_system,
        label_en="Nested catalog created",
        screenshot_name="nested-catalog-created",
        details="Вложенный каталог создан внутри родительского — в дереве он отображается с отступом. Так выстраивается иерархия любой глубины: например, «Договоры → 2024 → Январь».",
        details_en="The nested catalog is created inside its parent — in the tree it shows with an indent. This builds a hierarchy of any depth: for example, 'Contracts → 2024 → January'.",
        focus=None,
    )
    await office_e2e_catalog_context_action(ui_page_system, child_title, "Редактировать", "Edit")
    edit_modal = ui_page_system.locator("office-catalog-edit-modal")
    await expect(edit_modal).to_be_visible(timeout=30000)
    await edit_modal.locator("input.field-pill-input").first.fill(renamed_title)
    await office_e2e_click_modal_button(edit_modal, "Сохранить", "Save")
    await expect(edit_modal).to_be_hidden(timeout=45000)
    renamed_row = office_e2e_catalog_row(ui_page_system, renamed_title)
    await expect(renamed_row).to_be_visible(timeout=30000)
    await scenario.step(
        "Каталог переименован",
        ui_page_system,
        label_en="Catalog renamed",
        screenshot_name="catalog-renamed",
        details="Каталог получил новое название — оно сразу обновилось в дереве и в списке. Все документы внутри остались на месте, переименование ничего не перемещает.",
        details_en="The catalog got a new name — it updated immediately in the tree and in the list. All documents inside stayed in place, renaming moves nothing.",
        focus=renamed_row,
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
        details=(
            "**Демонстрация результата.** Слева — дерево всех каталогов, сверху — цепочка пути: видно, где вы "
            "находитесь, и любой уровень открывается одним нажатием на сегмент пути. Заблудиться во вложенных "
            "папках невозможно.\n\n"
            "**Итог.** Чтобы перейти к соседней папке, выберите её в дереве слева."
        ),
        details_en=(
            "**Result demonstration.** On the left is the tree of all catalogs, on top the breadcrumb path: "
            "you always see where you are, and any level opens with one click on a path segment. It is "
            "impossible to get lost in nested folders.\n\n"
            "**Summary.** Select a sibling folder in the tree on the left to move to it."
        ),
        focus=None,
    )
