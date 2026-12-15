"""E2E: проводник документов — поиск, сортировка, представления."""

from __future__ import annotations

import re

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
    description=(
        "**Для чего:** освоить проводник документов — поиск по названию, виды списка, избранное и "
        "панель сведений о файле.\n"
        "\n"
        "**Какие проблемы решает:** поиск фильтрует список на лету — не нужно листать длинные "
        "каталоги; звёздочка избранного собирает частые файлы в одном месте; переключатель "
        "список/сетка подстраивает вид под задачу.\n"
        "\n"
        "**Результат:** нужные документы находятся, важное добавлено в избранное."
    ),
    description_en=(
        "**Purpose:** master the document explorer — search by name, list views, favorites and the "
        "file details panel.\n"
        "\n"
        "**Problems solved:** search filters the list instantly — no need to scroll long catalogs; "
        "the favorite star collects frequent files in one place; the list/grid toggle adapts the view "
        "to the task.\n"
        "\n"
        "**Result:** needed documents are found, important ones added to favorites."
    ),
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
        details="Откройте каталог — все его документы и вложенные папки видны одним списком: название, тип и дата изменения у каждой строки. Отсюда документ открывается одним нажатием, а по папке можно провалиться вглубь.",
        details_en="Open the catalog — all its documents and nested folders are listed with name, type and modification date. A document opens with one click, and a folder can be entered to go deeper.",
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
        details="Над списком есть переключатель вида. Список удобен, когда важны даты и сортировка; сетка показывает документы крупными карточками — так проще узнавать файлы визуально. Выбранный вид запоминается.",
        details_en="Above the list there is a view toggle. The list is convenient for dates and sorting; the grid shows documents as large cards — easier to recognize files visually. The chosen view is remembered.",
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
        details="Начните вводить название в строке поиска — список отфильтруется на лету и оставит только подходящие документы. Так не нужно листать длинные каталоги: пара букв — и нужный файл перед вами.",
        details_en="Start typing a name in the search box — the list filters instantly and keeps only matching documents. No need to scroll long catalogs: a couple of letters and the file you need is in front of you.",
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
        details="Панель сведений справа показывает всё о выбранном файле: размер, автор, даты, кто имеет доступ. Отсюда же выполняются действия — переименовать, поделиться, удалить.",
        details_en="The details panel on the right shows everything about the selected file: size, author, dates, who has access. Actions are performed from here too — rename, share, delete.",
        focus=details,
    )
    star_btn = details.get_by_role("button", name=re.compile(r"избранн", re.I))
    await star_btn.click()
    await scenario.step(
        "Документ добавлен в избранное",
        ui_page_system,
        label_en="Document starred",
        screenshot_name="document-starred",
        details="Звёздочка на документе зажглась — файл попал в «Избранное». Теперь он доступен в один клик из одноимённого раздела, где бы он ни лежал.",
        details_en="The star on the document lit up — the file is in 'Favorites'. Now it is one click away in the eponymous section, wherever it is stored.",
        focus=star_btn,
    )
    await office_e2e_refresh_documents(ui_page_system)
    await expect(ui_page_system.locator("platform-file-row").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Список обновлён",
        ui_page_system,
        label_en="List refreshed",
        screenshot_name="list-refreshed",
        details=(
            "**Демонстрация результата.** Список обновился и показывает актуальное состояние каталога. "
            "Изменения подтягиваются автоматически — если коллега добавил файл, вы это увидите.\n\n"
            "**Итог.** Найденный документ можно открыть из текущего списка."
        ),
        details_en=(
            "**Result demonstration.** The list refreshed and shows the catalog's current state. Changes pull "
            "in automatically — if a colleague adds a file, you will see it.\n\n"
            "**Summary.** Open the document you found directly from the current list."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="office",
    tag="explorer",
    doc_slug="explorer-nested-catalog-row",
    title="Office: подкаталог в таблице проводника",
    title_en="Office: nested catalog in explorer table",
    description="**Для чего:** навигация по вложенным каталогам в проводнике — папки открываются прямо из общего списка, как на компьютере.\n\n**Какие проблемы решает:** документы и подкаталоги живут в едином списке — привычная навигация без обучения; панель сведений показывает всё о выбранном каталоге, а цепочка пути не даёт заблудиться.\n\n**Результат:** вы уверенно перемещаетесь по иерархии любой глубины.",
    description_en="**Purpose:** navigate nested catalogs in the explorer — folders open right from the common list, like on a computer.\n\n**Problems solved:** documents and subcatalogs live in a single list — familiar navigation with no training; the details panel shows everything about the selected catalog, and the breadcrumb path keeps you oriented.\n\n**Result:** you confidently move through hierarchies of any depth.",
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
        details="Вложенный каталог отображается в списке как обычная строка с иконкой папки. Документы и папки живут в едином списке — навигация привычная, как на компьютере.",
        details_en="The nested catalog shows in the list as a regular row with a folder icon. Documents and folders live in a single list — familiar navigation, like on a computer.",
        focus=catalog_row,
    )
    await scenario.step(
        "Выберите строку подкаталога",
        ui_page_system,
        label_en="Select the subfolder row",
        screenshot_name="starting-screen",
        details="Нажмите на строку один раз, чтобы посмотреть сведения о папке, оставаясь в текущем каталоге.",
        details_en="Click once to inspect the folder without leaving the current directory.",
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
        details="Панель сведений показывает всё о каталоге: название, владельца, количество документов и дату создания. Здесь же доступны основные действия — переименовать, открыть доступ или удалить.",
        details_en="The details panel shows everything about the catalog: name, owner, document count and creation date. The main actions are here too — rename, share or delete.",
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
        details=(
            "**Демонстрация результата.** Вложенная папка открывается двойным кликом — как в проводнике на "
            "компьютере. Внутри видны её документы, а вернуться назад поможет цепочка пути наверху.\n\n"
            "**Итог.** Подкаталоги доступны и в таблице, и в дереве папок."
        ),
        details_en=(
            "**Result demonstration.** A nested folder opens with a double click — like in your computer's "
            "file manager. Inside you see its documents, and the breadcrumb path on top helps you go back.\n\n"
            "**Summary.** Subfolders are available in both the table and the folder tree."
        ),
        focus=None,
    )
