"""E2E: мобильный shell Office."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_create_empty_document,
    office_e2e_expect_editor_loaded,
    office_e2e_explorer,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog_mobile,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="mobile",
    doc_slug="mobile-documents-workflow",
    title="Office: мобильный интерфейс документов",
    title_en="Office: mobile documents workflow",
    description=(
        "**Для чего:** Найдите нужный документ на телефоне и откройте доступные действия.\n\n"
        "**Какие проблемы решает:** нижняя навигация держит разделы под большим пальцем; вкладки "
        "Files/Recent переключаются свайпом; при открытии редактора навигация прячется, отдавая экран "
        "документу.\n\n"
        "**Результат:** документы доступны с мобильного так же полно, как с компьютера."
    ),
    description_en=(
        "**Purpose:** Find a document on your phone and view its available actions.\n\n"
        "**Problems solved:** bottom navigation keeps sections under your thumb; Files/Recent tabs "
        "switch with a swipe; when the editor opens, navigation hides, giving the screen to the "
        "document.\n\n"
        "**Result:** documents are as fully available on mobile as on a computer."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_office_mobile_documents_workflow(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    auth_token_system: str,
    frontend_di,
) -> None:
    doc_title = f"Mobile {unique_id}"
    await ui_page_system.set_viewport_size({"width": 390, "height": 844})
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="mob", di=frontend_di
    )
    bottom_nav = ui_page_system.locator("platform-bottom-nav")
    await expect(bottom_nav).to_be_visible(timeout=30000)
    await scenario.step(
        "Мобильная нижняя навигация",
        ui_page_system,
        label_en="Mobile bottom navigation",
        screenshot_name="mobile-bottom-navigation",
        details="Нижняя панель навигации на мобильном держит основные разделы под большим пальцем: файлы, поиск, избранное. Одной рукой доступно всё.",
        details_en="The bottom navigation bar on mobile keeps the main sections under your thumb: files, search, favorites. Everything within one-handed reach.",
        focus=bottom_nav,
    )
    await bottom_nav.locator("button.nav-tab").filter(has_text="Недавние").click()
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=15000)
    await scenario.step(
        "Переключение Files / Recent",
        ui_page_system,
        label_en="Files and Recent tabs",
        screenshot_name="files-and-recent-tabs",
        details="Вкладки сверху переключают два режима: Files — вся структура каталогов, Recent — последние открытые документы. Быстрый доступ к текущей работе и полный обзор архива в одном окне.",
        details_en="The tabs on top switch two modes: Files — the whole catalog structure, Recent — recently opened documents. Quick access to current work and full archive overview in one window.",
        focus=office_e2e_explorer(ui_page_system),
    )
    await bottom_nav.locator("button.nav-tab").filter(has_text="Файлы").click()
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="mobile"
    )
    file_id = await office_api_create_empty_document(
        office_ui.origin,
        auth_token_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=doc_title,
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    mobile_catalog_btn = office_e2e_explorer(ui_page_system).locator("button.mobile-catalog-btn")
    await expect(mobile_catalog_btn).to_be_visible(timeout=30000)
    await scenario.step(
        "Выбор каталога на мобильном",
        ui_page_system,
        label_en="Mobile catalog picker",
        screenshot_name="mobile-catalog-picker",
        details="На телефоне каталоги открываются тем же деревом, адаптированным под палец: крупные строки, свайп-навигация. Вся работа с документами доступна с мобильного.",
        details_en="On the phone catalogs open in the same tree, adapted for touch: large rows, swipe navigation. All document work is available on mobile.",
        focus=mobile_catalog_btn,
    )
    await office_e2e_select_catalog_mobile(ui_page_system, f"mobile-{unique_id}")
    row = ui_page_system.locator(
        f'platform-file-row[file-name="{doc_title}"], platform-file-card[file-name="{doc_title}"]'
    ).first
    await expect(row).to_be_attached(timeout=45000)
    await row.evaluate(
        "\n        (el) => {\n            el.scrollIntoView({ block: 'center', inline: 'nearest' });\n            el.dispatchEvent(new CustomEvent('activate', { bubbles: true, composed: true }));\n        }\n        "
    )
    await office_e2e_expect_editor_loaded(ui_page_system)
    await expect(bottom_nav).to_be_hidden(timeout=15000)
    await scenario.step(
        "Редактор скрывает bottom nav",
        ui_page_system,
        label_en="Editor hides bottom nav",
        screenshot_name="editor-hides-bottom-nav",
        details=(
            "**Демонстрация результата.** Когда открыт редактор, нижняя навигация прячется — весь экран отдан "
            "документу. Панель вернётся сама, как только редактор закроется.\n\n"
            "**Итог.** Чтобы вернуться к списку файлов на телефоне, закройте редактор."
        ),
        details_en=(
            "**Result demonstration.** When the editor is open, the bottom navigation hides — the whole "
            "screen is given to the document. The bar returns by itself once the editor closes.\n\n"
            "**Summary.** Close the editor to return to the file list on your phone."
        ),
        focus=None,
    )
    _ = file_id
