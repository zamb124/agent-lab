"""Документационные сценарии RAG: загрузка документов и умный поиск.

L2-маршруты поверх getting-started: отдельно показываем карточку
документа со статусом индексации (число страниц) и страницу поиска
с оценкой совпадения и фрагментом текста.
"""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.harness import AppUI, rag_nav, ui_form_submit, ui_set_platform_field
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)
_DOC_TEXT = "Регламент доставки. Самовывоз со склада — будни 10:00–19:00. Курьерская доставка по городу — в день заказа при оформлении до 15:00. Хрупкий товар дополнительно обматываем пупырчатой плёнкой."


async def _rag_create_namespace(page: Page, name: str) -> None:
    """Создаёт пространство через модалку и открывает его карточку."""
    await expect(page.locator("rag-namespaces-page")).to_be_visible(timeout=30000)
    await page.locator("rag-namespaces-page page-header platform-button[icon=plus]").first.click()
    modal = page.locator("rag-namespace-create-modal")
    await expect(modal).to_be_visible(timeout=15000)
    await ui_set_platform_field(modal.locator("platform-field[type='string']").first, name)
    create_btn = ui_form_submit(modal)
    await expect(create_btn).to_be_enabled(timeout=10000)
    await create_btn.click()
    await expect(modal).to_be_hidden(timeout=30000)
    card = page.locator("rag-namespaces-page platform-picker-card", has_text=name).first
    await expect(card).to_be_visible(timeout=15000)
    await card.locator(".picker-card").click()
    await expect(page.locator("rag-namespace-page")).to_be_visible(timeout=15000)


async def _rag_upload(page: Page, tmp_path, filename: str = "reglament.txt") -> None:
    doc_path = tmp_path / filename
    doc_path.write_text(_DOC_TEXT, encoding="utf-8")
    await page.locator("rag-namespace-page input[type=file]").set_input_files(str(doc_path))
    await expect(page.locator("rag-namespace-page .document-card")).to_be_visible(timeout=60000)


@pytest.mark.scenario(
    service="rag",
    tag="documents",
    doc_slug="upload-and-index-documents",
    title="Загружаем документ и ждём, пока он проиндексируется",
    title_en="Upload a document and wait for it to be indexed",
    description=(
        "**Для чего:** Проверьте по статусу файла, закончилась ли индексация и готов ли он к поиску.\n\n"
        "**Какие проблемы решает:** Загрузка и индексация заканчиваются в разное время. Для поиска "
        "важен статус обработки файла.\n\n"
        "**Результат:** карточка документа показывает статус «Проиндексирован» — файл участвует в "
        "поиске."
    ),
    description_en=(
        "**Purpose:** Check whether indexing has finished and the file is ready to search.\n\n"
        "**Problems solved:** Uploading and indexing finish at different times. Check processing "
        "status before searching.\n\n"
        "**Result:** the document card shows «Indexed» status — the file is searchable."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_rag_upload_and_index(
    scenario: ScenarioRecorder, rag_ui: AppUI, ui_page_system: Page, unique_id: str, tmp_path
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await rag_ui.open(page)
    await rag_ui.expect_shell(page)
    namespace_name = f"kb-{unique_id[:6]}"
    await _rag_create_namespace(page, namespace_name)
    await _rag_upload(page, tmp_path)
    doc_status = page.locator("rag-namespace-page .doc-status").first
    await expect(doc_status).to_have_attribute("data-status", "completed", timeout=90000)
    await scenario.step(
        "Дождитесь индексации документа",
        page,
        screenshot_name="document-indexed",
        label_en="Wait for the document to be indexed",
        details="Откройте пространство и загрузите файл кнопкой «Загрузить» или перетащите его в пунктирную зону. Под именем файла появится статус: сначала «Индексируется…», затем «Проиндексирован» — с этого момента документ участвует в поиске.",
        details_en="Open the space and upload a file with the «Upload» button or drag it into the dashed zone. Under the file name a status appears: first «Indexing…», then «Indexed» — from that moment the document is searchable.",
        focus=doc_status,
    )
    await scenario.step(
        "Найдите файл в списке",
        page,
        label_en="Locate the file",
        screenshot_name="starting-screen",
        details=(
            "Сравните имя загруженного файла с оригиналом. Если загрузили несколько версий, определите, "
            "какую нужно оставить."
        ),
        details_en="Match the filename to the original. Decide which copy to keep if you uploaded multiple versions.",
        focus=None,
    )
    await scenario.step(
        "Сверьте статус обработки",
        page,
        label_en="Check processing status",
        screenshot_name="main-controls",
        details=(
            "Дождитесь завершения индексации перед поиском. Пока файл обрабатывается, нужный фрагмент "
            "может отсутствовать в выдаче."
        ),
        details_en=(
            "Wait for indexing to finish before searching. Results may omit passages while the file is "
            "being processed."
        ),
        focus=None,
    )
    remove_btn = page.locator("rag-namespace-page platform-file-card platform-button[icon='trash']")
    await expect(remove_btn).to_be_visible(timeout=10000)
    await expect(doc_status).to_have_attribute("data-status", "completed")
    await scenario.step(
        "При необходимости удалите документ",
        page,
        screenshot_name="document-card-actions",
        label_en="Delete the document if needed",
        details=(
            "**Демонстрация результата.** Статус «Проиндексирован» означает, что файл доступен для поиска. "
            "Корзина справа открывает подтверждение удаления. После подтверждения документ исчезнет "
            "из поиска вместе с загруженным в эту базу файлом. Для этого примера сохраните документ.\n\n"
            "**Итог.** Вы умеете загружать файлы и понимать по статусу «Проиндексирован», что документ "
            "готов к поиску."
        ),
        details_en=(
            "**Result demonstration.** The «Indexed» status means the document is searchable. "
            "The trash button on the right opens a confirmation dialog. Confirming removes the document "
            "from search and deletes the file uploaded to this knowledge base. Keep the document for this example.\n\n"
            "**Summary.** You can upload files and tell from the «Indexed» status that a document is "
            "ready for search."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="rag",
    tag="search",
    doc_slug="semantic-search-demo",
    title="Ищем документ по смыслу: оценка совпадения и фрагмент",
    title_en="Find a document by meaning: match score and excerpt",
    description=(
        "**Для чего:** Сравните найденный отрывок с вопросом и научитесь понимать оценку поиска.\n\n"
        "**Какие проблемы решает:** точные слова из документа не вспомнить. Поиск по смыслу находит "
        "нужный фрагмент и показывает оценку сходства.\n\n"
        "**Результат:** карточка результата с оценкой сходства и фрагментом текста документа."
    ),
    description_en=(
        "**Purpose:** Compare a passage with your question and interpret the similarity score.\n\n"
        "**Problems solved:** you rarely remember the exact wording. Semantic search finds the right "
        "passage and shows a similarity score.\n\n"
        "**Result:** a result card with a similarity score and the document excerpt."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_rag_semantic_search(
    scenario: ScenarioRecorder, rag_ui: AppUI, ui_page_system: Page, unique_id: str, tmp_path
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await rag_ui.open(page)
    await rag_ui.expect_shell(page)
    namespace_name = f"kb-{unique_id[:6]}"
    await _rag_create_namespace(page, namespace_name)
    await _rag_upload(page, tmp_path)
    await expect(page.locator("rag-namespace-page .doc-status").first).to_have_attribute(
        "data-status", "completed", timeout=90000
    )
    await rag_nav(page, 1, page_selector="rag-search-page")
    await ui_set_platform_field(
        page.locator("rag-search-page platform-field").first, namespace_name
    )
    await ui_set_platform_field(
        page.locator("rag-search-page .query-field"), "как упаковывают бьющийся товар"
    )
    await scenario.step(
        "Задайте вопрос своими словами",
        page,
        screenshot_name="search-query",
        wait_for_toasts=True,
        label_en="Ask in your own words",
        details="Откройте «Поиск» в меню слева, выберите пространство и напишите вопрос как спросили бы коллегу — например, «как упаковывают бьющийся товар». Точных слов «пупырчатая плёнка» в запросе нет — умный поиск ищет по смыслу.",
        details_en="Open «Search» in the left menu, pick the space and type the question as you would ask a colleague — e.g. «how do they pack fragile goods». The exact words «bubble wrap» are not in the query — semantic search works by meaning.",
        focus=page.locator("rag-search-page .query-field").first,
    )
    result_card = page.locator("rag-search-page .result-card").first
    for _ in range(30):
        await page.locator("rag-search-page .search-btn").click()
        try:
            await expect(result_card).to_be_visible(timeout=5000)
            break
        except AssertionError:
            continue
    await expect(result_card).to_be_visible(timeout=10000)
    await scenario.step(
        "Запустите поиск и откройте результаты",
        page,
        label_en="Run the search and review the results",
        screenshot_name="matching-passage",
        details="Нажмите кнопку поиска. В списке найдите карточку с отрывком из регламента доставки.",
        details_en="Select Search and look for the card with a passage from the delivery policy.",
        focus=result_card,
    )
    await expect(result_card.locator(".result-meta")).to_contain_text(re.compile(r"(Стр\.|Page) 1"))
    await expect(result_card.locator("button.result-title")).to_contain_text("reglament.txt")
    score = result_card.locator(".result-score")
    await expect(score).to_have_text(re.compile(r"^(?:Оценка|Score) -?\d+[.,]\d{3}$"))
    await scenario.step(
        "Посмотрите оценку сходства",
        page,
        label_en="Read the similarity score",
        screenshot_name="similarity-score",
        details="Чем ближе текст к вопросу по смыслу, тем выше оценка. Прочитайте сам отрывок перед ответом покупателю.",
        details_en="A higher score means a closer match. Read the passage before replying to the customer.",
        focus=score,
    )
    await expect(result_card.locator(".result-content")).to_contain_text("пупырчатой плёнкой")
    await scenario.step(
        "Проверьте, что написано об упаковке",
        page,
        screenshot_name="search-result",
        label_en="Check the packing instructions",
        details=(
            "**Демонстрация результата.** Найдите в отрывке слова «пупырчатой плёнкой» и сравните их с "
            "вопросом об упаковке хрупкого товара.\n\n"
            "**Итог.** Сравнивайте оценки в пределах одного запроса. Для проверки откройте "
            "исходную инструкцию."
        ),
        details_en=(
            "**Result demonstration.** Look for the reference to bubble wrap in the passage about packing "
            "fragile goods.\n\n"
            "**Summary.** Compare scores within the same search. Open the source document "
            "to verify the answer."
        ),
        focus=None,
    )
    await result_card.locator("button.result-title").click()
    await expect(page.locator("platform-file-viewer-modal")).to_be_visible(timeout=15000)
