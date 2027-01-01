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
from tests.ui.harness import AppUI, ui_wait_ws_open
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="views",
    doc_slug="views-and-trash",
    title="Office: недавние, избранное и корзина",
    title_en="Office: recent, starred, and trash",
    description=(
        "**Для чего:** Переключите вид списка и найдите удалённые документы в корзине.\n\n"
        "**Какие проблемы решает:** «Недавние» возвращают к утреннему файлу в один клик; удалённое не "
        "исчезает бесследно — корзина хранит файлы до окончательного решения, восстановление занимает "
        "одно нажатие.\n\n"
        "**Результат:** вы умеете находить рабочие файлы мгновенно и не боитесь случайных удалений."
    ),
    description_en=(
        "**Purpose:** Switch file views and find deleted documents in the trash.\n\n"
        "**Problems solved:** Recents return you to this morning's file in one click; deleted items "
        "don't vanish — the trash keeps files until the final decision, restoration takes one click.\n\n"
        "**Result:** you can find working files instantly and don't fear accidental deletions."
    ),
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
    await ui_page_system.locator("office-document-editor-page platform-button.stage-back button").click()
    await expect(explorer).to_be_visible(timeout=5000)
    await scenario.step(
        "Документ в недавних",
        ui_page_system,
        label_en="Document in recent",
        screenshot_name="document-in-recent",
        details="Документ появился в разделе «Недавние» сразу после открытия. Список ведётся автоматически — ничего отмечать вручную не нужно.",
        details_en="The document appeared in 'Recents' right after opening. The list is maintained automatically — nothing to mark manually.",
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
        details="«Недавние» показывает документы, с которыми вы работали в последние дни, — в порядке открытия. Вернуться к утреннему файлу проще всего именно здесь.",
        details_en="'Recents' shows the documents you worked with in the last days — in opening order. Getting back to this morning's file is easiest right here.",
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
        details="«Избранное» собирает отмеченные звёздочкой документы со всех каталогов в одном месте. Часто используемые файлы всегда под рукой — не нужно вспоминать, где они лежат.",
        details_en="'Favorites' collects starred documents from all catalogs in one place. Frequently used files are always at hand — no need to remember where they live.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=doc_title)
        .first,
    )
    await office_api_delete_document_auth(
        office_ui.origin, auth_token_system, file_id, namespace=namespace
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await ui_wait_ws_open(ui_page_system)
    await office_e2e_select_nav_view(ui_page_system, "Удалённые", "Deleted")
    await expect(
        explorer.locator("platform-file-row, platform-file-card").filter(has_text=doc_title).first
    ).to_be_visible(timeout=5000)
    await scenario.step(
        "Раздел «Удалённые»",
        ui_page_system,
        label_en="Deleted view",
        screenshot_name="deleted-view",
        details="Раздел «Удалённые» — это корзина: здесь лежат все удалённые файлы. Отсюда документ можно вернуть одним нажатием или стереть навсегда.",
        details_en="The 'Deleted' section is the trash: all removed files lie here. From here a document can be restored with one click or erased forever.",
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
        details="Документ вернулся из корзины на своё прежнее место со всем содержимым. Восстановление занимает одно нажатие.",
        details_en="The document returned from the trash to its original place with all content. Restoration takes one click.",
        focus=explorer.locator("platform-file-row, platform-file-card")
        .filter(has_text=doc_title)
        .first,
    )
    await office_api_delete_document_auth(
        office_ui.origin, auth_token_system, file_id, namespace=namespace
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await ui_wait_ws_open(ui_page_system)
    await office_e2e_select_nav_view(ui_page_system, "Удалённые", "Deleted")
    deleted_row = ui_page_system.locator("platform-file-row").filter(has_text=doc_title).first
    await expect(deleted_row).to_be_visible(timeout=30_000)
    await deleted_row.click()
    details = explorer.locator("office-file-details-panel")
    await details.get_by_role("button", name="Удалить навсегда").click()
    await office_e2e_confirm_delete(ui_page_system)
    await scenario.step(
        "Документ удалён навсегда",
        ui_page_system,
        label_en="Document permanently deleted",
        screenshot_name="document-permanently-deleted",
        details=(
            "**Демонстрация результата.** Документ удалён окончательно — из корзины и из системы. Это "
            "действие необратимое, поэтому система спрашивает подтверждение.\n\n"
            "**Итог.** После окончательного удаления восстановить файл из корзины нельзя."
        ),
        details_en=(
            "**Result demonstration.** The document is permanently deleted — from the trash and from the "
            "system. This action is irreversible, so the system asks for confirmation.\n\n"
            "**Summary.** After permanent deletion, the file cannot be restored from the trash."
        ),
        focus=None,
    )
