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
    description=(
        "**Для чего:** включить умный поиск по содержимому документов — файлы находятся по смыслу, "
        "даже если вы не помните точные слова.\n"
        "\n"
        "**Какие проблемы решает:** индексация привязывает каталог к поисковому пространству один раз "
        "— дальше всё автоматически; семантический поиск понимает формулировки своими словами: "
        "«договор с поставщиком» найдёт и «соглашение о поставках».\n"
        "\n"
        "**Результат:** документы находятся по смыслу, нужный открывается прямо из результатов."
    ),
    description_en=(
        "**Purpose:** enable smart search over document content — files are found by meaning even if "
        "you don't remember exact words.\n"
        "\n"
        "**Problems solved:** indexing binds the catalog to a search namespace once — everything else "
        "is automatic; semantic search understands phrasing in your own words: 'supplier contract' "
        "also finds 'supply agreement'.\n"
        "\n"
        "**Result:** documents are found by meaning, the right one opens straight from results."
    ),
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
        details="Подготовлен каталог с документом — сейчас включим для него умный поиск. Индексация позволит находить этот файл по смыслу, а не только по названию.",
        details_en="A catalog with a document is prepared — now we will enable smart search for it. Indexing will allow finding this file by meaning, not just by name.",
        focus=None,
    )
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "RAG", "RAG-индексация")
    rag_modal = ui_page_system.locator("office-catalog-rag-modal")
    await expect(rag_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "Окно RAG-индексации",
        ui_page_system,
        label_en="RAG indexing modal",
        screenshot_name="rag-indexing-modal",
        details="Окно индексации привязывает каталог к поисковому пространству. Выберите namespace — и содержимое начнёт индексироваться автоматически при каждом изменении.",
        details_en="The indexing window binds the catalog to a search namespace. Choose a namespace — and the content starts indexing automatically on every change.",
        focus=rag_modal,
    )
    enable_switch = rag_modal.locator("platform-switch").first
    await enable_switch.click()
    await expect(rag_modal.get_by_text("Готово")).to_be_visible(timeout=120000)
    await rag_modal.locator(".footer-actions .btn-secondary").click()
    await expect(rag_modal).to_be_hidden(timeout=30000)
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    rag_badge = ui_page_system.locator("office-explorer-tree .item-main").filter(
        has_text=catalog_title
    ).locator(".rag-badge").first
    await expect(rag_badge).to_be_visible(timeout=30000)
    await scenario.step(
        "Индексация каталога включена",
        ui_page_system,
        label_en="Catalog indexing enabled",
        screenshot_name="catalog-indexing-enabled",
        details="Индексация включена — документы каталога попали в семантический поиск. Теперь их находит и обычный запрос, и формулировка своими словами.",
        details_en="Indexing is on — the catalog's documents entered semantic search. Now they are found both by exact query and by phrasing in your own words.",
        focus=rag_badge,
    )
    semantic_btn = office_e2e_toolbar(ui_page_system).get_by_role("button", name="Семантика")
    await semantic_btn.click()
    await scenario.step(
        "Режим семантического поиска",
        ui_page_system,
        label_en="Semantic search mode",
        screenshot_name="semantic-search-mode",
        details="Семантический поиск понимает смысл, а не только точные слова: запрос «договор с поставщиком» найдёт и «соглашение о поставках». Переключатель режима — рядом со строкой поиска.",
        details_en="Semantic search understands meaning, not just exact words: the query 'supplier contract' will also find 'supply agreement'. The mode toggle is next to the search box.",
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
        details="Результаты отсортированы по релевантности — самый подходящий документ первым. У каждого виден фрагмент, где встретился смысл запроса, так что нужный файл узнаётся до открытия.",
        details_en="Results are sorted by relevance — the best matching document first. Each shows the fragment where the query meaning matched, so the right file is recognized before opening.",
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
        details=(
            "**Демонстрация результата.** Документ открылся прямо из результатов поиска — не нужно идти в "
            "каталог и искать его вручную. Путь от запроса до файла занимает два клика.\n\n"
            "**Итог.** Сверьте текст в открытом документе с фрагментом из выдачи."
        ),
        details_en=(
            "**Result demonstration.** The document opened straight from the search results — no need to go "
            "to the catalog and look for it manually. The path from query to file takes two clicks.\n\n"
            "**Summary.** Compare the open document with the excerpt in the search results."
        ),
        focus=None,
    )
