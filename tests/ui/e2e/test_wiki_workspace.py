"""E2E: работа со страницами базы знаний."""

from __future__ import annotations

import re
from base64 import b64encode

import pytest
from playwright.async_api import Page, expect

from apps.frontend.di import FrontendDi
from tests.core.files.golden.bytes import png_with_text
from tests.office.helpers import upload_office_file_bytes
from tests.ui.e2e.office_e2e_helpers import office_e2e_namespace_headers
from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_activate_namespace_for_next_load,
)
from tests.ui.e2e.ui_gallery import VIEWPORTS, capture_dialog
from tests.ui.e2e.wiki_e2e_helpers import (
    wiki_api_create_page,
    wiki_e2e_open_page,
    wiki_e2e_open_with_namespace,
    wiki_e2e_set_locale_ru,
    wiki_e2e_title_input,
    wiki_e2e_tree_row,
)
from tests.ui.harness import AppUI, ui_set_platform_field
from tests.ui.personas import UiTestUser
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="wiki",
    tag="pages",
    doc_slug="create-and-edit-page",
    title="Wiki: создание и правка страницы",
    title_en="Wiki: create and edit a page",
    description=(
        "**Для чего:** Создайте страницу Wiki, добавьте текст и проверьте сохранение правок.\n\n"
        "**Какие проблемы решает:** вы увидите, где добавить страницу и как убедиться, что "
        "автосохранение действительно сохранило материал.\n\n"
        "**Результат:** страница остаётся заполненной после перезагрузки."
    ),
    description_en=(
        "**Purpose:** Create a Wiki page, add text and verify your changes were saved.\n\n"
        "**Problems solved:** you will see where to add a page and how to confirm that autosave "
        "preserved the material.\n\n"
        "**Result:** the page remains filled after a reload."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_wiki_create_and_edit_page(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    _ = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="edit", di=frontend_di)
    await scenario.step(
        "Открыта база знаний",
        page,
        label_en="Knowledge base opened",
        screenshot_name="kb-opened",
        details=(
            "Откройте Wiki и посмотрите на дерево страниц слева. Здесь создают "
            "и выбирают материалы базы знаний."
        ),
        details_en=(
            "Open Wiki and review the page tree on the left. This is where "
            "knowledge-base materials are created and selected."
        ),
        focus=None,
    )

    await page.locator("wiki-sidebar [data-wiki-create-page]").click()
    title_input = wiki_e2e_title_input(page)
    await expect(title_input).to_be_visible(timeout=30_000)
    await scenario.step(
        "Создана пустая страница",
        page,
        label_en="Empty page created",
        screenshot_name="empty-page-created",
        details=(
            "Нажмите кнопку создания страницы над деревом. В центре откроется "
            "пустой редактор с полем заголовка."
        ),
        details_en=(
            "Click the create-page button above the tree. An empty editor with "
            "a title field opens in the centre."
        ),
        focus=title_input,
    )

    title = f"Регламент {unique_id}"
    await title_input.fill(title)
    editor = page.locator("wiki-page-view .pm-editor")
    await expect(editor).to_be_visible(timeout=30_000)
    await editor.click()
    await page.keyboard.type("Первый абзац регламента.")

    save_state = page.locator("wiki-page-view .save-state")
    await expect(save_state).to_have_attribute("data-state", "done", timeout=30_000)
    await scenario.step(
        "Заголовок и текст сохранены",
        page,
        label_en="Title and text saved",
        screenshot_name="title-text-saved",
        details=(
            "Введите название и первый абзац. Индикатор сохранения подтвердит, "
            "что текст записан и страницу можно безопасно закрыть."
        ),
        details_en=(
            "Enter the title and first paragraph. The save indicator confirms "
            "that the text is stored and the page can be safely closed."
        ),
        focus=editor,
    )

    _ = await page.reload(wait_until="domcontentloaded")
    await expect(wiki_e2e_title_input(page)).to_have_value(title, timeout=30_000)
    await expect(page.locator("wiki-page-view .pm-editor")).to_contain_text(
        "Первый абзац регламента."
    )
    await scenario.step(
        "После перезагрузки содержимое на месте",
        page,
        label_en="Content persisted after reload",
        screenshot_name="content-after-reload",
        details=(
            "**Демонстрация результата.** Перезагрузите страницу: сохранённые "
            "заголовок и абзац снова видны в редакторе.\n\n"
            "**Итог.** Теперь вы умеете создать страницу и проверить работу "
            "автосохранения."
        ),
        details_en=(
            "**Result demonstration.** Reload the page: the saved title and "
            "paragraph are still visible in the editor.\n\n"
            "**Summary.** You can now create a page and verify autosave."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="wiki",
    tag="pages",
    doc_slug="page-move-and-reorder",
    title="Wiki: перемещение страницы в другой раздел",
    title_en="Wiki: move a page to another section",
    description=(
        "**Для чего:** Перенесите страницу в другой раздел и измените порядок страниц в дереве.\n\n"
        "**Какие проблемы решает:** структура меняется, и материал нужно переместить без копирования "
        "текста и потери вложенности.\n\n"
        "**Результат:** страница отображается внутри нового раздела."
    ),
    description_en=(
        "**Purpose:** Move a page to another section and reorder pages in the tree.\n\n"
        "**Problems solved:** when the structure changes, the material must move without copying text "
        "or losing its hierarchy.\n\n"
        "**Result:** the page appears inside the new section."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_wiki_move_page_to_other_parent(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="move", di=frontend_di)
    parent_id = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace=namespace, title=f"Раздел А {unique_id}",
    )
    other_id = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace=namespace, title=f"Раздел Б {unique_id}",
    )
    child_id = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace=namespace,
        title=f"Страница {unique_id}", parent_page_id=parent_id,
    )

    _ = await page.reload(wait_until="domcontentloaded")
    await expect(page.locator("wiki-sidebar")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте дерево разделов",
        page,
        label_en="Open the section tree",
        screenshot_name="sections-tree-opened",
        details=(
            "Откройте Wiki и найдите дерево страниц слева. В нём видны "
            "разделы, между которыми можно переносить материалы."
        ),
        details_en=(
            "Open Wiki and find the page tree on the left. It shows the "
            "sections between which materials can be moved."
        ),
        focus=None,
    )
    parent_row = wiki_e2e_tree_row(page, parent_id)
    await expect(parent_row).to_be_visible(timeout=30_000)
    await parent_row.locator(f'[data-twisty="{parent_id}"]').click()
    child_row = wiki_e2e_tree_row(page, child_id)
    await expect(child_row).to_be_visible(timeout=15_000)
    await scenario.step(
        "Страница лежит в разделе А",
        page,
        label_en="The page sits in section A",
        screenshot_name="page-in-section-a",
        details=(
            "В дереве слева страница вложена в «Раздел А». Чтобы перенести её, "
            "нажмите правой кнопкой по строке страницы и выберите «Переместить»."
        ),
        details_en=(
            "In the left tree the page is nested under Section A. To move it, "
            "right-click the page row and choose Move."
        ),
        focus=child_row,
    )

    await child_row.click(button="right")
    menu = page.locator("platform-menu")
    await expect(menu).to_be_visible(timeout=15_000)
    await menu.get_by_text("Переместить", exact=False).first.click()
    modal = page.locator("wiki-move-page-modal")
    await expect(modal).to_be_visible(timeout=15_000)
    await scenario.step(
        "Выберите новый раздел в диалоге",
        page,
        label_en="Pick the new section in the dialog",
        screenshot_name="move-dialog",
        details=(
            "В диалоге «Переместить страницу» выберите пространство и новую "
            "родительскую страницу — или «В корень», чтобы страница оказалась "
            "на верхнем уровне."
        ),
        details_en=(
            "In the Move page dialog pick the space and the new parent page — "
            "or To root to put the page at the top level."
        ),
        focus=modal,
    )

    parent_field = modal.locator("platform-field").nth(1)
    await ui_set_platform_field(parent_field, other_id)
    await modal.locator("[data-wiki-move-submit]").click()
    await expect(modal).not_to_be_visible(timeout=30_000)

    await other_row_locator_expand(page, other_id, child_id)
    await scenario.step(
        "Страница перенесена в раздел Б",
        page,
        label_en="The page moved to section B",
        screenshot_name="page-in-section-b",
        details=(
            "**Демонстрация результата.** В дереве страница теперь вложена "
            "в «Раздел Б» — вся структура ссылок и вложенных страниц "
            "сохранилась.\n\n"
            "**Итог.** Разделы базы знаний перестраиваются без копипаста."
        ),
        details_en=(
            "**Result demonstration.** In the tree the page is now nested "
            "under Section B — the whole link structure and nested pages "
            "are preserved.\n\n"
            "**Summary.** Knowledge base sections can be restructured without "
            "copy-paste."
        ),
        focus=None,
    )


async def other_row_locator_expand(page: Page, other_id: str, child_id: str) -> None:
    """Раздел Б раскрыт, внутри видна перенесённая страница."""
    other_row = wiki_e2e_tree_row(page, other_id)
    await expect(other_row).to_be_visible(timeout=30_000)
    twisty = other_row.locator(f'[data-twisty="{other_id}"]')
    if await twisty.count() > 0:
        await twisty.click()
    await expect(wiki_e2e_tree_row(page, child_id)).to_be_visible(timeout=15_000)


@pytest.mark.scenario(
    service="wiki",
    tag="pages",
    doc_slug="navigate-tree",
    title="Wiki: навигация по дереву страниц",
    title_en="Wiki: navigating the page tree",
    description=(
        "**Для чего:** Найдите вложенную страницу по дереву разделов базы знаний.\n\n"
        "**Какие проблемы решает:** в большой базе знаний материалы скрыты в разделах, и нужно быстро "
        "понять их иерархию.\n\n"
        "**Результат:** выбранная вложенная страница открыта в редакторе."
    ),
    description_en=(
        "**Purpose:** Follow the knowledge base hierarchy to find a nested page.\n\n"
        "**Problems solved:** in a large knowledge base, materials sit inside sections and their "
        "hierarchy must be easy to follow.\n\n"
        "**Result:** the selected nested page is open in the editor."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_wiki_navigate_tree(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="tree", di=frontend_di)

    parent_id = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=f"Раздел {unique_id}",
    )
    child_id = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=f"Вложенная {unique_id}",
        parent_page_id=parent_id,
    )

    _ = await page.reload(wait_until="domcontentloaded")
    await expect(page.locator("wiki-sidebar")).to_be_visible(timeout=30_000)
    # Сайдбар монтируется раньше, чем приходит дерево выбранного пространства.
    parent_row = wiki_e2e_tree_row(page, parent_id)
    await expect(parent_row).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте дерево базы знаний",
        page,
        label_en="Open the knowledge-base tree",
        screenshot_name="knowledge-tree-opened",
        details=(
            "Откройте Wiki и посмотрите на дерево слева. Свернутые разделы "
            "показывают, где находятся вложенные материалы."
        ),
        details_en=(
            "Open Wiki and review the tree on the left. Collapsed sections "
            "show where nested materials are stored."
        ),
        focus=None,
    )
    await scenario.step(
        "В дереве появился раздел",
        page,
        label_en="Section appeared in the tree",
        screenshot_name="tree-section-visible",
        details=(
            "Найдите нужный раздел по названию. Стрелка рядом с ним показывает, "
            "что внутри есть вложенные страницы."
        ),
        details_en=(
            "Find the required section by name. Its arrow shows that nested "
            "pages are available inside."
        ),
        focus=parent_row,
    )

    await parent_row.locator(f'[data-twisty="{parent_id}"]').click()
    child_row = wiki_e2e_tree_row(page, child_id)
    await expect(child_row).to_be_visible(timeout=15_000)
    await scenario.step(
        "Раздел раскрыт, видна вложенная страница",
        page,
        label_en="Section expanded, nested page visible",
        screenshot_name="nested-page-visible",
        details=(
            "Нажмите стрелку у раздела. Под ним появится строка вложенной "
            "страницы, которую можно открыть."
        ),
        details_en=(
            "Click the section arrow. The nested page row appears below it "
            "and is ready to open."
        ),
        focus=child_row,
    )

    await child_row.click()
    await expect(wiki_e2e_title_input(page)).to_have_value(
        f"Вложенная {unique_id}", timeout=30_000
    )
    await scenario.step(
        "Вложенная страница открыта",
        page,
        label_en="Nested page opened",
        screenshot_name="nested-page-opened",
        details=(
            "**Демонстрация результата.** Нажмите вложенную страницу: её "
            "название появится в редакторе.\n\n"
            "**Итог.** Теперь вы умеете раскрывать разделы и переходить к "
            "вложенным материалам."
        ),
        details_en=(
            "**Result demonstration.** Click the nested page: its title appears "
            "in the editor.\n\n"
            "**Summary.** You can now expand sections and navigate to nested "
            "materials."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="wiki",
    tag="search",
    doc_slug="search-pages",
    title="Wiki: поиск по базе знаний",
    title_en="Wiki: searching the knowledge base",
    description=(
        "**Для чего:** Найдите страницу Wiki по словам из названия или текста.\n\n"
        "**Какие проблемы решает:** когда название забыто, поиск помогает найти материал по словам из "
        "его содержимого.\n\n"
        "**Результат:** найденная страница открыта из списка результатов."
    ),
    description_en=(
        "**Purpose:** Look up a Wiki page using words from its title or text.\n\n"
        "**Problems solved:** when the title is forgotten, search locates the material using words "
        "from its content.\n\n"
        "**Result:** the found page is opened from the results list."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_wiki_search_pages(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="search", di=frontend_di)

    marker = f"кофемолка{unique_id}"
    page_id = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=f"Инструкция {unique_id}",
        markdown=f"# Инструкция\n\nОбслуживание {marker} по регламенту.",
    )

    _ = await page.goto(f"{wiki_ui.origin}/wiki/search")
    search_input = page.locator("wiki-search-page [data-wiki-search-input] input")
    await expect(search_input).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте поиск базы знаний",
        page,
        screenshot_name="search-modes-opened",
        label_en="Open knowledge-base search",
        details=(
            "Откройте поиск Wiki. Здесь можно сравнить обычный поиск по словам "
            "с режимом «Смысл» для запроса другими формулировками."
        ),
        details_en=(
            "Open Wiki search. Here you can compare exact-word search with "
            "Meaning mode for differently worded queries."
        ),
        focus=None,
    )
    await scenario.step(
        "Открыт поиск",
        page,
        label_en="Search opened",
        screenshot_name="search-opened",
        details=(
            "Откройте раздел поиска Wiki. В центре появится строка, куда можно "
            "ввести запомнившийся фрагмент текста."
        ),
        details_en=(
            "Open Wiki search. A central field appears where you can enter a "
            "remembered fragment of text."
        ),
        focus=None,
    )

    await search_input.fill(marker)
    await expect(search_input).to_have_value(marker)
    await scenario.step(
        "Введите фрагмент текста",
        page,
        label_en="Enter a text fragment",
        screenshot_name="search-query-entered",
        details=(
            "Введите редкое слово или фразу из нужного материала. Такой запрос "
            "сокращает список до подходящих страниц."
        ),
        details_en=(
            "Enter a distinctive word or phrase from the material. This query "
            "narrows the list to matching pages."
        ),
        focus=search_input,
    )
    hit = page.locator(f'wiki-search-page [data-wiki-hit="{page_id}"]')
    await expect(hit).to_be_visible(timeout=30_000)
    await scenario.step(
        "Страница найдена по тексту",
        page,
        label_en="Page found by text",
        screenshot_name="page-found-by-text",
        details=(
            "Проверьте результат с нужным названием. Совпадение означает, что "
            "поиск нашёл введённый фрагмент в содержимом страницы."
        ),
        details_en=(
            "Check the result with the expected title. The match means search "
            "found the entered fragment in the page content."
        ),
        focus=hit,
    )

    await hit.click()
    await expect(wiki_e2e_title_input(page)).to_have_value(
        f"Инструкция {unique_id}", timeout=30_000
    )
    await scenario.step(
        "Результат поиска открыт",
        page,
        label_en="Search result opened",
        screenshot_name="search-result-opened",
        details=(
            "**Демонстрация результата.** Нажмите результат: найденная страница "
            "откроется с правильным заголовком.\n\n"
            "**Итог.** Теперь вы умеете находить материал по тексту и сразу "
            "переходить к нему."
        ),
        details_en=(
            "**Result demonstration.** Click the result: the found page opens "
            "with the expected title.\n\n"
            "**Summary.** You can now find material by its text and open it "
            "directly."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="wiki",
    tag="access",
    doc_slug="public-link",
    title="Wiki: публичная ссылка на раздел",
    title_en="Wiki: public link to a section",
    description=(
        "**Для чего:** Откройте раздел по публичной ссылке и проверьте, что доступно читателю.\n\n"
        "**Какие проблемы решает:** внешний участник получает один адрес и читает раздел вместе с "
        "подстраницами без входа в систему.\n\n"
        "**Результат:** публичная страница и её вложенный материал доступны по одной ссылке."
    ),
    description_en=(
        "**Purpose:** Open a section through a public link and check what a reader can see.\n\n"
        "**Problems solved:** an external participant receives one address and reads the section and "
        "its subpages without signing in.\n\n"
        "**Result:** the public page and its nested material are available through one link."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_wiki_public_link(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    ui_page_anonymous: Page,
    auth_token_system: str,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    title = "Встреча партнёров"
    introduction = "Ждём вас в четверг к 10 утра в зале «Маяк»."
    instructions = "У стойки регистрации назовите свою фамилию и получите пропуск."
    namespace = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="public", di=frontend_di)

    page_id = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=title,
        markdown=introduction + "\n\n## Программа\n\n- 10:00 — знакомство и кофе\n- 10:30 — обсуждение проекта\n- 11:30 — вопросы",
    )
    child_title = "Как пройти в зал"
    _ = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=child_title,
        parent_page_id=page_id,
        markdown=instructions + "\n\nПоднимитесь на второй этаж. Зал «Маяк» будет справа от лестницы.",
    )
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)

    await page.locator("wiki-page-view [data-wiki-page-menu]").click()
    await page.locator('platform-menu [data-menu-item="access"]').click()
    access_modal = page.locator("wiki-page-access-modal")
    await expect(access_modal).to_be_visible(timeout=15_000)
    await expect(access_modal.locator("[data-download-notice]")).to_be_visible()
    await scenario.step(
        "Открыто окно доступа",
        page,
        label_en="Access modal opened",
        screenshot_name="access-modal-opened",
        details=(
            "Откройте меню страницы и выберите «Доступ». В этом окне "
            "настраивается ссылка для внешних читателей. Отключение ссылки не удалит уже скачанные копии."
        ),
        details_en=(
            "Open the page menu and choose Access. This dialog configures the "
            "link for external readers. Turning it off will not delete downloaded copies."
        ),
        focus=access_modal.locator("[data-wiki-public-link]"),
    )

    await access_modal.locator("[data-wiki-public-link]").click()
    await expect(access_modal.locator("[data-wiki-copy-link]")).to_be_visible(timeout=15_000)
    link_url = await access_modal.locator("[data-wiki-link-url]").inner_text()
    await scenario.step(
        "Публичная ссылка включена",
        page,
        label_en="Public link enabled",
        screenshot_name="public-link-enabled",
        details=(
            "Включите публичную ссылку. После включения появятся готовый адрес "
            "и кнопка копирования для отправки гостю."
        ),
        details_en=(
            "Enable the public link. The ready address and copy button appear "
            "so you can send it to a guest."
        ),
        focus=access_modal.locator("[data-wiki-copy-link]"),
    )

    await wiki_e2e_set_locale_ru(ui_page_anonymous)
    _ = await ui_page_anonymous.goto(link_url.strip(), wait_until="domcontentloaded")
    site = ui_page_anonymous.locator("wiki-public-preview-page")
    await expect(site).to_contain_text(introduction, timeout=30_000)
    await scenario.step(
        "Раздел открыт без входа в систему",
        ui_page_anonymous,
        label_en="Section opened without signing in",
        screenshot_name="public-section-opened",
        details=(
            "Откройте ссылку в окне без авторизации. Текст раздела должен быть "
            "виден сразу, без формы входа."
        ),
        details_en=(
            "Open the link in a signed-out window. The section text must be "
            "visible immediately, without a sign-in form."
        ),
        focus=None,
    )

    await site.locator("platform-tree").get_by_text(child_title).click()
    await expect(site).to_contain_text(instructions, timeout=30_000)
    await expect(site.locator("platform-breadcrumbs")).to_contain_text(
        title, timeout=15_000
    )
    await scenario.step(
        "Подстраница открыта по той же ссылке",
        ui_page_anonymous,
        label_en="Subpage opened via the same link",
        screenshot_name="public-subpage-opened",
        details=(
            "**Демонстрация результата.** Слева выберите «Как пройти в зал». "
            "Гость видит инструкцию и может вернуться к программе встречи по названию раздела вверху.\n\n"
            "**Итог.** По одной ссылке гости увидят раздел и его опубликованные подстраницы. "
            "Перед отправкой проверьте, что все материалы в меню можно показывать гостям."
        ),
        details_en=(
            "**Result demonstration.** Select the directions on the left. "
            "Guests can read them and return to the agenda by clicking the section title above.\n\n"
            "**Summary.** One link gives guests access to the section and its published subpages. "
            "Check that everything in the menu is safe to share before sending the link."
        ),
        focus=None,
    )

    # В широком окне обе панели дерева уже есть в DOM, но скрыты.
    await ui_page_anonymous.set_viewport_size(VIEWPORTS["mobile"])
    await site.locator(".nav-btn").click()
    tree = ui_page_anonymous.locator("wiki-public-tree-sheet[open]")
    parent = tree.get_by_text(title, exact=True).first
    await expect(parent).to_be_visible()
    await capture_dialog(ui_page_anonymous, "wiki", "wiki.public_tree", "mobile")
    await parent.click()
    await expect(tree).to_be_hidden()
    await expect(site).to_contain_text(introduction)

    await access_modal.locator(".header-buttons button:has(platform-icon[name=close])").click()
    await expect(access_modal).to_be_hidden()
    await page.set_viewport_size(VIEWPORTS["mobile"])
    for icon, tag, kind in (
        ("trace-tree", "wiki-tree-sheet", "wiki.tree"),
        ("user", "platform-service-switcher-sheet", "platform.service_switcher"),
    ):
        await page.locator(f"platform-bottom-nav button:has(platform-icon[name='{icon}'])").click()
        sheet = page.locator(f"{tag}[open]")
        await expect(sheet.locator(".panel")).to_be_visible()
        if kind == "wiki.tree":
            await expect(sheet).to_contain_text(title)
        else:
            await expect(sheet.locator("platform-services-launcher button.tile").first).to_be_visible()
        await capture_dialog(page, "wiki", kind, "mobile")
        await sheet.locator(".close-btn").click()
        await expect(sheet).to_be_hidden()


@pytest.mark.scenario(
    service="wiki",
    tag="search",
    doc_slug="semantic-vs-text-search",
    title="Wiki: поиск по тексту и по смыслу",
    title_en="Wiki: text search vs meaning search",
    description=(
        "**Для чего:** Сравните поиск по словам и по смыслу на одном примере.\n\n"
        "**Какие проблемы решает:** не помните точное название документа? Режим «Смысл» найдёт "
        "страницу по описанию, даже если слова в запросе другие.\n\n"
        "**Результат:** страница найдена по смыслу — без точного совпадения слов."
    ),
    description_en=(
        "**Purpose:** Compare keyword and semantic search using the same example.\n\n"
        "**Problems solved:** can't remember the exact document title? The «Meaning» mode finds the "
        "page by description even when the words differ.\n\n"
        "**Result:** the page is found by meaning — with no exact word match."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_wiki_semantic_vs_text_search(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(
        wiki_ui, page, unique_id, suffix="sem", di=frontend_di
    )

    # Страница написана «своими словами»: точной фразы запроса в ней нет.
    page_id = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=f"Ежегодный отдых {unique_id}",
        markdown=(
            "# Ежегодный отдых\n\nСотрудник подаёт заявление на "
            "ежегодный оплачиваемый отпуск за две недели до даты."
        ),
    )

    _ = await page.goto(f"{wiki_ui.origin}/wiki/search")
    search_input = page.locator("wiki-search-page [data-wiki-search-input] input")
    await expect(search_input).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте режимы поиска",
        page,
        screenshot_name="semantic-search-opened",
        label_en="Open search modes",
        details=(
            "Откройте поиск Wiki. Переключатель над результатами позволяет "
            "сравнить точное совпадение слов с поиском по смыслу."
        ),
        details_en=(
            "Open Wiki search. The switch above the results lets you compare "
            "exact-word matching with meaning-based search."
        ),
        focus=None,
    )

    # Запрос другими словами: «Страницы» (точный текст) ничего не находят.
    await search_input.fill("как уйти в отпуск")
    empty = page.locator("wiki-search-page .state")
    await expect(empty).to_contain_text("Ничего не найдено", timeout=30_000)
    await scenario.step(
        "Поиск по тексту не нашёл",
        page,
        screenshot_name="lexical-empty",
        label_en="Text search found nothing",
        details=(
            "В запросе нет слов из документа — режим «Страницы» ищет "
            "точные совпадения и честно отвечает «Ничего не найдено». "
            "Это не значит, что страницы нет."
        ),
        details_en=(
            "The query has none of the document's words — the «Pages» "
            "mode looks for exact matches and honestly reports "
            "«Nothing found». That doesn't mean the page is missing."
        ),
        focus=search_input,
    )

    await page.locator("wiki-search-page platform-segmented-control") \
        .get_by_role("button", name="Смысл", exact=True).click()
    hit = page.locator(f'wiki-search-page [data-wiki-hit="{page_id}"]')
    await expect(hit).to_be_visible(timeout=30_000)
    await scenario.step(
        "«Смысл» нашёл страницу",
        page,
        screenshot_name="semantic-hit",
        label_en="Meaning found the page",
        details=(
            "Переключаемся на «Смысл»: поиск понимает, что «уйти в "
            "отпуск» — это про «ежегодный отдых», и показывает нужную "
            "страницу. Работает настоящий смысловой индекс базы знаний."
        ),
        details_en=(
            "Switch to «Meaning»: search understands that «going on "
            "leave» is about «annual rest» and shows the right page. "
            "This runs the real semantic index of the knowledge base."
        ),
        focus=hit,
    )

    await hit.click()
    await expect(wiki_e2e_title_input(page)).to_have_value(
        f"Ежегодный отдых {unique_id}", timeout=30_000
    )
    await scenario.step(
        "Страница открылась",
        page,
        screenshot_name="semantic-page-opened",
        label_en="The page opened",
        details=(
            "**Демонстрация результата.** Клик по смысловому результату "
            "открывает нужную страницу с заголовком «Ежегодный отдых».\n\n"
            "**Итог.** Не помните точные слова — ищите по смыслу: "
            "база знаний найдёт нужное."
        ),
        details_en=(
            "**Result demonstration.** Clicking the semantic result opens the "
            "correct Annual leave page.\n\n"
            "**Summary.** Don't remember exact words — search by "
            "meaning: the knowledge base will find what you need."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="wiki",
    tag="access",
    doc_slug="access-roles",
    title="Wiki: доступ к странице и роли участников",
    title_en="Wiki: page access and member roles",
    description=(
        "**Для чего:** Выберите роль для участника и проверьте, кто может менять страницы Wiki.\n\n"
        "**Какие проблемы решает:** внутренний регламент или черновик не должен видеть весь офис — "
        "показываем его только тем, кому нужно.\n\n"
        "**Результат:** страница ограничена, участник добавлен читателем и открывает её у себя."
    ),
    description_en=(
        "**Purpose:** Choose a member role and check who can edit Wiki pages.\n\n"
        "**Problems solved:** an internal policy or draft should not be visible to the whole office — "
        "show it only to those who need it.\n\n"
        "**Result:** the page is restricted, a member is added as viewer and opens it on their side."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_wiki_access_roles(
    scenario: ScenarioRecorder,
    wiki_ui: AppUI,
    ui_page_system: Page,
    ui_page_system_member: Page,
    auth_token_system: str,
    ui_user_system_member: UiTestUser,
    unique_id: str,
    frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(
        wiki_ui, page, unique_id, suffix="acl", di=frontend_di
    )
    page_id = await wiki_api_create_page(
        wiki_ui.origin,
        auth_token_system,
        namespace=namespace,
        title=f"Регламент {unique_id}",
        markdown="# Регламент\n\nВнутренний документ только для своих.",
    )
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)

    await page.locator("wiki-page-view [data-wiki-page-menu]").click()
    await page.locator('platform-menu [data-menu-item="access"]').click()
    access_modal = page.locator("wiki-page-access-modal")
    await expect(access_modal).to_be_visible(timeout=15_000)
    await scenario.step(
        "Откройте настройки доступа",
        page,
        label_en="Open access settings",
        screenshot_name="access-settings-opened",
        details=(
            "В меню страницы выберите «Доступ». Здесь задают видимость "
            "документа и роли конкретных участников."
        ),
        details_en=(
            "Choose Access from the page menu. This dialog controls document "
            "visibility and roles for individual members."
        ),
        focus=None,
    )

    await access_modal.locator("[data-wiki-visibility]").click()
    await expect(
        access_modal.locator("[data-wiki-member-add]")
    ).to_be_visible(timeout=15_000)
    await scenario.step(
        "Страница ограничена — появился список участников",
        page,
        label_en="Page restricted — members list appeared",
        screenshot_name="restricted-members-section",
        details=(
            "В окне «Доступ» включаем «Только участники»: теперь страницу "
            "не видит вся компания — только владелец и люди из списка."
        ),
        details_en=(
            "In the «Access» dialog turn on «Members only»: the page is "
            "no longer visible to the whole company — only to the owner "
            "and people on the list."
        ),
        focus=access_modal.locator("[data-wiki-member-add]"),
    )

    member_user_id = ui_user_system_member.user_id
    if member_user_id is None:
        raise AssertionError("У тестового участника должен быть user_id")
    member_field = access_modal.locator("platform-field").nth(0)
    await ui_set_platform_field(member_field, member_user_id)
    await access_modal.locator("[data-wiki-member-add]").click()
    member_row = access_modal.locator(
        f'[data-wiki-member="{member_user_id}"]'
    )
    await expect(member_row).to_be_visible(timeout=15_000)
    await expect(member_row).to_contain_text("Чтение", timeout=15_000)
    await scenario.step(
        "Участник добавлен с ролью «Читатель»",
        page,
        label_en="Member added with «Viewer» role",
        screenshot_name="member-added-viewer",
        details=(
            "В строке «Добавить участника» выбираем коллегу и роль: "
            "«Читатель» — только читает, «Редактор» — может править. "
            "Коллега появляется в списке со своей ролью."
        ),
        details_en=(
            "In «Add member» pick a colleague and a role: «Viewer» — "
            "read only, «Editor» — can edit. The colleague appears in "
            "the list with their role."
        ),
        focus=member_row,
    )

    member = ui_page_system_member
    await sync_e2e_activate_namespace_for_next_load(member, namespace)
    await wiki_e2e_set_locale_ru(member)
    await wiki_e2e_open_page(member, wiki_ui.origin, page_id)
    await expect(
        member.locator("wiki-page-view")
    ).to_contain_text("Внутренний документ только для своих.", timeout=30_000)
    await scenario.step(
        "Читатель открыл страницу",
        member,
        label_en="Viewer opened the page",
        screenshot_name="viewer-opens-page",
        details=(
            "**Демонстрация результата.** Участник открывает ту же страницу "
            "в своей базе знаний и читает закрытый документ.\n\n"
            "**Итог.** Ограниченная страница доступна только выбранным "
            "людям с нужной ролью."
        ),
        details_en=(
            "**Result demonstration.** The selected member opens the same page "
            "and reads the restricted document in their knowledge base.\n\n"
            "**Summary.** A restricted page is only available to selected "
            "people with the right role."
        ),
        focus=None,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(150)
async def test_wiki_cover_picker_reuses_documents_and_uploads_images(
    wiki_ui: AppUI, ui_page_system: Page, auth_token_system: str, frontend_di: FrontendDi,
    office_client_http, auth_headers_system, unique_id: str,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="cover", di=frontend_di)
    page_id = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace=namespace, title=f"Обложки {unique_id}", markdown="Логотип",
    )
    title = f"logo-{unique_id}"
    logo = title + ".png"
    existing = await upload_office_file_bytes(
        office_client_http, office_e2e_namespace_headers(auth_headers_system, namespace),
        filename=logo, content=png_with_text("LOGO"), content_type="image/png", namespace=namespace,
    )
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)
    starts: list[str] = []
    page.on("request", lambda request: starts.append(request.url) if request.url.endswith("/files/uploads") else None)
    await page.locator("wiki-page-view [data-wiki-page-menu]").click()
    await page.locator('platform-menu [data-menu-item="add_cover"]').click()
    modal = page.locator("platform-file-picker-modal[open]")
    await ui_set_platform_field(modal.locator('platform-field[input-type="search"]'), logo)
    await modal.locator("platform-file-card").filter(has_text=title).locator(".card").click(timeout=15_000)
    cover = page.locator("wiki-page-view .cover")
    await expect(cover).to_have_attribute("style", re.compile(re.escape(str(existing["file_id"]))))
    assert not starts
    for index, event in enumerate(("paste", "drop"), 1):
        await cover.hover()
        await cover.locator(".cover-actions platform-button").first.click()
        async with page.expect_response("**/files/uploads/*/complete", timeout=30_000) as uploaded:
            await modal.locator(".drop-zone").evaluate(
                """(target, [kind, encoded]) => {
                    const data = new DataTransfer();
                    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
                    data.items.add(new File([bytes], kind + '.png', { type: 'image/png' }));
                    const options = { bubbles: true, cancelable: true };
                    target.dispatchEvent(kind === 'paste'
                        ? new ClipboardEvent(kind, { ...options, clipboardData: data })
                        : new DragEvent(kind, { ...options, dataTransfer: data }));
                }""",
                [event, b64encode(png_with_text(event)).decode()],
            )
        response = await uploaded.value
        assert response.ok, await response.text()
        file_id = (await response.json())["file_id"]
        await expect(cover).to_have_attribute("style", re.compile(re.escape(file_id)))
        assert len(starts) == index
    await page.reload()
    await expect(cover).to_have_attribute("style", re.compile(re.escape(file_id)), timeout=15_000)
