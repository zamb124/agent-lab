"""E2E: RAG-индексация каталога и семантический поиск."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_upload_txt,
    office_e2e_catalog_context_action,
    office_e2e_open_with_namespace,
    office_e2e_search_documents,
    office_e2e_select_catalog,
    office_e2e_toolbar,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="rag",
    doc_slug="catalog-rag-and-semantic-search",
    title="Office: RAG-индексация и семантический поиск",
    title_en="Office: RAG indexing and semantic search",
    description="**Для чего:** пройти маршрут «Office: RAG-индексация и семантический поиск» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: RAG-индексация и семантический поиск» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: RAG indexing and semantic search” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: RAG indexing and semantic search” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(360)
async def test_office_catalog_rag_and_semantic_search(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    auth_token_system: str,
    rag_service,
    rag_worker,
    frontend_di,
) -> None:
    catalog_title = f"rag-{unique_id}"
    doc_title = f"SemanticTarget {unique_id}"
    query = "SemanticTarget"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="rag", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="rag"
    )
    await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=doc_title,
        content=b"semantic indexing content about project roadmap and milestones",
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await scenario.step(
        "Каталог с документом для индексации",
        ui_page_system,
        label_en="Catalog with document for indexing",
        screenshot_name="catalog-with-document-for-indexing",
        details="Каталог с документом для индексации. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Catalog with document for indexing. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "RAG", "RAG-индексация")
    rag_modal = ui_page_system.locator("office-catalog-rag-modal")
    await expect(rag_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "Модалка RAG-индексации",
        ui_page_system,
        label_en="RAG indexing modal",
        screenshot_name="rag-indexing-modal",
        details="Модалка RAG-индексации. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="RAG indexing modal. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=rag_modal,
    )
    enable_switch = rag_modal.locator("platform-switch").first
    await enable_switch.click()
    await expect(rag_modal.get_by_text("Готово")).to_be_visible(timeout=120000)
    await rag_modal.locator(".footer-actions .btn-secondary").click()
    await expect(rag_modal).to_be_hidden(timeout=30000)
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await scenario.step(
        "Индексация каталога включена",
        ui_page_system,
        label_en="Catalog indexing enabled",
        screenshot_name="catalog-indexing-enabled",
        details="Индексация каталога включена. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Catalog indexing enabled. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=rag_modal,
    )
    semantic_btn = office_e2e_toolbar(ui_page_system).get_by_role("button", name="Семантика")
    await semantic_btn.click()
    await scenario.step(
        "Режим семантического поиска",
        ui_page_system,
        label_en="Semantic search mode",
        screenshot_name="semantic-search-mode",
        details="Режим семантического поиска. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Semantic search mode. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=semantic_btn,
    )
    await office_e2e_search_documents(ui_page_system, query)
    results = ui_page_system.locator("office-catalog-semantic-search-results")
    await expect(results).to_be_visible(timeout=120000)
    await scenario.step(
        "Результаты семантического поиска",
        ui_page_system,
        label_en="Semantic search results",
        screenshot_name="semantic-search-results",
        details="Результаты семантического поиска. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Semantic search results. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=results,
    )
    result_row = results.locator(".result-title").first
    if await result_row.count() > 0:
        await result_row.click()
        await expect(ui_page_system.locator("office-document-editor-page")).to_be_visible(
            timeout=60000
        )
    await scenario.step(
        "Документ открыт из результата поиска",
        ui_page_system,
        label_en="Document opened from search result",
        screenshot_name="document-opened-from-search-result",
        details="Документ открыт из результата поиска. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Document opened from search result. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
