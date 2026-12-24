"""Документационный сценарий памяти агента: вспомнить записанное.

Банк памяти отвечает на вопросы обычным поиском NetWorkle: точный запрос
находит память по словам, семантический — по смыслу, а на незнакомое банк
честно отвечает пустотой вместо выдумок.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.networkle_activity_tasks_helpers import (
    networkle_api_create_entity,
    networkle_api_ensure_namespace,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_PHONE = ViewportSize(width=390, height=844)


@pytest.mark.scenario(
    service="networkle",
    tag="memory",
    doc_slug="memory-recall",
    title="Как найти заметку в банке памяти с телефона",
    title_en="Find a note in a memory bank on your phone",
    description=(
        "**Для чего:** Узнайте, какие записи агент находит перед ответом на вопрос.\n\n"
        "**Какие проблемы решает:** Необязательно листать все заметки или помнить точный заголовок. "
        "Можно начать с нескольких слов.\n\n"
        "**Результат:** Вы найдёте просьбу Ивана и вернётесь к списку записей."
    ),
    description_en=(
        "**Purpose:** See which records the agent retrieves before answering a question.\n\n"
        "**Problems solved:** A few words are enough to start a search when you have forgotten the "
        "title or the date.\n\n"
        "**Result:** You will find Ivan’s request and return to the full list of notes."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_networkle_memory_recall(
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    namespace = f"clients-{unique_id[:5]}"
    memory_text = "Иван предпочитает короткие отчёты. Просит указывать только цифры и сроки."

    await networkle_api_ensure_namespace(networkle_ui.origin, auth_token_system, namespace=namespace, template_id="agent_memory")
    await networkle_api_create_entity(
        networkle_ui.origin,
        auth_token_system,
        entity_type="note",
        namespace=namespace,
        name="Как Ивану отправлять отчёты",
        description=memory_text,
    )

    await sync_e2e_activate_namespace_for_next_load(page, namespace)
    await networkle_ui.open(page)

    # Шаг 1. Память лежит в банке
    await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
    notes_page = page.locator("networkle-daily-notes-page")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await page.set_viewport_size(_PHONE)
    search_input = notes_page.locator("platform-modal-search-field input:visible").first
    await expect(search_input).to_be_visible(timeout=15_000)
    await scenario.step(
        "Найдите строку поиска",
        page,
        screenshot_name="memory-in-bank",
        focus=search_input,
        label_en="Find the search field",
        details="В NetWorkle откройте банк компании и перейдите в «Заметки». Строка поиска находится над лентой «Ежедневника».",
        details_en="In NetWorkle, open your company bank and go to Notes. The search field is above the daily feed.",
    )

    # Шаг 2. Точный вопрос — память находится по словам
    await search_input.click()
    await search_input.fill("короткие отчёты")
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await expect(notes_page.locator(".match-score")).to_be_visible(timeout=20_000)
    await scenario.step(
        "Введите несколько слов из заметки",
        page,
        screenshot_name="memory-search-exact",
        focus=search_input,
        label_en="Enter a few words from the note",
        details="Введите «короткие отчёты». Под строкой поиска появится карточка «Как Ивану отправлять отчёты». В тексте видна просьба клиента указывать только цифры и сроки.",
        details_en="Enter «короткие отчёты» (short reports). A card titled ‘How to send reports to Ivan’ appears below the search box. The text says Ivan wants figures and deadlines only.",
    )

    # Шаг 3. Семантический вопрос — память находится по смыслу
    await search_input.click()
    await search_input.fill("")
    await expect(notes_page.locator(".match-score")).to_have_count(0)
    await search_input.fill("как Иван любит отчёты")
    await expect(notes_page.locator(".match-score")).to_be_visible(timeout=20_000)
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible()
    await scenario.step(
        "Попробуйте другую формулировку",
        page,
        screenshot_name="memory-search-semantic",
        focus=search_input,
        label_en="Try different wording",
        details="Замените запрос на «как Иван любит отчёты». Проверьте имя клиента и текст. Нажмите Enter в поиске, чтобы открыть первую заметку. Другой результат можно выбрать стрелками.",
        details_en="Try «как Иван любит отчёты» (how Ivan likes reports). Check the customer’s name and the text. Press Enter in the search field to open the first note. Use the arrow keys to select a different result.",
    )

    # Из результата возвращаемся к исходному запросу и выбранной заметке.
    await search_input.press("ArrowDown")
    result = notes_page.locator(".note-open").first
    await expect(result).to_be_focused()
    await result.press("ArrowUp")
    await expect(search_input).to_be_focused()
    await search_input.press("Enter")
    await expect(page.locator("networkle-note-card-view h1.title")).to_be_visible(timeout=30_000)
    await page.go_back()
    await expect(search_input).to_have_value("как Иван любит отчёты", timeout=20_000)
    await expect(result).to_be_focused(timeout=20_000)
    await expect(notes_page.locator(".match-score")).to_be_visible()

    # Шаг 4. Честный ответ на незнакомое
    await search_input.click()
    await search_input.fill("марсианские переговоры")
    empty = notes_page.get_by_text("По запросу ничего не найдено", exact=True)
    await expect(empty).to_be_visible(timeout=25_000)
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_hidden(timeout=30_000)
    await scenario.step(
        "Что делать, если совпадений нет",
        page,
        screenshot_name="memory-search-honest-empty",
        focus=search_input,
        label_en="When there are no matches",
        details="По запросу «марсианские переговоры» записей нет. Проверьте написание или сократите запрос. Если хотите записать новую мысль и у вас нет черновика, нажмите «Создать заметку из запроса». Текст запроса станет заголовком.",
        details_en="A search for ‘Martian negotiations’ returns no records. Check the spelling or shorten the query. If you have no draft, choose “Use search as note title” to start a new note with the query as its title.",
    )

    await expect(notes_page.locator(".create-from-search")).to_be_visible()

    # Шаг 5. Возврат к ленте — память на месте
    await search_input.fill("")
    await expect(search_input).to_have_value("")
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Вернитесь к заметкам",
        page,
        screenshot_name="memory-feed-restored",
        focus=None,
        label_en="Return to your notes",
        details="**Демонстрация результата.** Очистите строку поиска. В «Ежедневнике» снова видна карточка с пожеланиями Ивана.\n\n**Итог.** Вы нашли нужную запись и очистили строку поиска. Сами заметки остались без изменений.",
        details_en="**Result demonstration.** Clear the search field. Ivan’s preferences appear in the feed again.\n\n**Summary.** You found the record and cleared the search field. The notes remain unchanged.",
    )

    # Проверяем переход из пустой выдачи, не сохраняя новую сущность.
    await search_input.fill("марсианские переговоры")
    await notes_page.locator(".create-from-search").click(timeout=25_000)
    composer = page.locator("networkle-note-card-view")
    await expect(composer.locator(".title-input")).to_have_value("марсианские переговоры", timeout=20_000)
