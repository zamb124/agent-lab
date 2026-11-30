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
    description="**Для чего:** пройти маршрут «Office: мобильный интерфейс документов» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: мобильный интерфейс документов» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: mobile documents workflow” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: mobile documents workflow” is complete and confirmed on the final screen.",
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
        details="Мобильная нижняя навигация. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Mobile bottom navigation. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=bottom_nav,
    )
    await bottom_nav.locator("button.nav-tab").filter(has_text="Недавние").click()
    await expect(office_e2e_explorer(ui_page_system)).to_be_visible(timeout=15000)
    await scenario.step(
        "Переключение Files / Recent",
        ui_page_system,
        label_en="Files and Recent tabs",
        screenshot_name="files-and-recent-tabs",
        details="Переключение Files / Recent. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Files and Recent tabs. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Выбор каталога на мобильном. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Mobile catalog picker. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Редактор скрывает bottom nav. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Editor hides bottom nav. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
    _ = file_id
