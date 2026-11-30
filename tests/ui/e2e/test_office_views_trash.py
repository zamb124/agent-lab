"""E2E: представления Recent, Starred, Deleted и корзина."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_delete_document_auth,
    office_api_upload_txt_auth,
    office_e2e_confirm_delete,
    office_e2e_explorer,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
    office_e2e_select_nav_view,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="views",
    doc_slug="views-and-trash",
    title="Office: недавние, избранное и корзина",
    title_en="Office: recent, starred, and trash",
    description="**Для чего:** пройти маршрут «Office: недавние, избранное и корзина» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: недавние, избранное и корзина» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: recent, starred, and trash” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: recent, starred, and trash” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_office_views_and_trash(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    auth_token_system: str,
    frontend_di,
) -> None:
    doc_title = f"Trash {unique_id}"
    catalog_title = f"views-{unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="view", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="views"
    )
    file_id = await office_api_upload_txt_auth(
        office_ui.origin,
        auth_token_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=doc_title,
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    explorer = office_e2e_explorer(ui_page_system)
    file_row = (
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=doc_title).first
    )
    await expect(file_row).to_be_visible(timeout=5000)
    await file_row.click()
    details = explorer.locator("office-file-details-panel")
    await details.get_by_role("button", name="Открыть").click()
    await expect(ui_page_system.locator("office-document-editor-page")).to_be_visible(timeout=5000)
    await ui_page_system.locator("office-document-editor-page button.stage-back").click()
    await expect(explorer).to_be_visible(timeout=5000)
    await scenario.step(
        "Документ в недавних",
        ui_page_system,
        label_en="Document in recent",
        screenshot_name="document-in-recent",
        details="Документ в недавних. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Document in recent. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=explorer,
    )
    await office_e2e_select_nav_view(ui_page_system, "Недавние", "Recent")
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=doc_title).first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Раздел «Недавние»",
        ui_page_system,
        label_en="Recent view",
        screenshot_name="recent-view",
        details="Раздел «Недавние». Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Recent view. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=doc_title)
        .first,
    )
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    details_row = ui_page_system.locator("platform-file-row").filter(has_text=doc_title).first
    await expect(details_row).to_be_visible(timeout=5000)
    await details_row.click()
    details = explorer.locator("office-file-details-panel")
    await details.get_by_role("button", name="В избранное").click()
    await office_e2e_select_nav_view(ui_page_system, "Избранное", "Starred")
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=doc_title).first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Раздел «Избранное»",
        ui_page_system,
        label_en="Starred view",
        screenshot_name="starred-view",
        details="Раздел «Избранное». Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Starred view. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=doc_title)
        .first,
    )
    await office_api_delete_document_auth(
        office_ui.origin, auth_token_system, file_id, namespace=namespace
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_nav_view(ui_page_system, "Удалённые", "Deleted")
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=doc_title).first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Раздел «Удалённые»",
        ui_page_system,
        label_en="Deleted view",
        screenshot_name="deleted-view",
        details="Раздел «Удалённые». Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Deleted view. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=doc_title)
        .first,
    )
    deleted_row = ui_page_system.locator("platform-file-row").filter(has_text=doc_title).first
    await deleted_row.click()
    details = explorer.locator("office-file-details-panel")
    await details.get_by_role("button", name="Восстановить").click()
    await expect(deleted_row).to_be_hidden(timeout=15000)
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=doc_title).first
    ).to_be_visible(timeout=30000)
    await scenario.step(
        "Документ восстановлен",
        ui_page_system,
        label_en="Document restored",
        screenshot_name="document-restored",
        details="Документ восстановлен. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Document restored. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=doc_title)
        .first,
    )
    await office_api_delete_document_auth(
        office_ui.origin, auth_token_system, file_id, namespace=namespace
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_nav_view(ui_page_system, "Удалённые", "Deleted")
    deleted_row = ui_page_system.locator("platform-file-row").filter(has_text=doc_title).first
    await expect(deleted_row).to_be_visible(timeout=5000)
    await deleted_row.click()
    details = explorer.locator("office-file-details-panel")
    await details.get_by_role("button", name="Удалить навсегда").click()
    await office_e2e_confirm_delete(ui_page_system)
    await scenario.step(
        "Документ удалён навсегда",
        ui_page_system,
        label_en="Document permanently deleted",
        screenshot_name="document-permanently-deleted",
        details="Документ удалён навсегда. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Document permanently deleted. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
