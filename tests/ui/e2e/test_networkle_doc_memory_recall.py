"""Документационный сценарий памяти агента: вспомнить записанное.

Банк памяти отвечает на вопросы обычным поиском NetWorkle: точный запрос
находит память по словам, семантический — по смыслу, а на незнакомое банк
честно отвечает пустотой вместо выдумок.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.networkle_activity_tasks_helpers import networkle_api_create_entity, networkle_api_ensure_namespace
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
    await expect(notes_page.locator('button.mobile-header-icon-btn[title="Поиск"]')).to_be_visible()
    await scenario.step(
        "Откройте поиск в заметках",
        page,
        screenshot_name="memory-in-bank",
        focus=notes_page.locator('button.mobile-header-icon-btn[title="Поиск"]'),
        label_en="Open search in Notes",
        details="В NetWorkle откройте банк компании и перейдите в «Заметки». Нажмите на лупу рядом с заголовком «Ежедневник». Поиск пригодится, когда договорённость осталась в старой записи.",
        details_en="In NetWorkle, open the company bank and go to Notes. Tap the magnifying glass next to the Daily notes heading. This is useful when the agreement is in an older entry.",
    )

    # Шаг 2. Точный вопрос — память находится по словам
    await notes_page.locator('button.mobile-header-icon-btn[title="Поиск"]').click()
    search_input = notes_page.locator("platform-modal-search-field input:visible").first
    await expect(search_input).to_be_visible(timeout=15_000)
    await search_input.click()
    await search_input.fill("короткие отчёты")
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await expect(notes_page.locator(".card-score")).to_be_visible(timeout=20_000)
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
    await expect(notes_page.locator(".card-score")).to_have_count(0)
    await search_input.fill("как Иван любит отчёты")
    await expect(notes_page.locator(".card-score")).to_be_visible(timeout=20_000)
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible()
    await scenario.step(
        "Попробуйте другую формулировку",
        page,
        screenshot_name="memory-search-semantic",
        focus=search_input,
        label_en="Try different wording",
        details="Замените запрос на «как Иван любит отчёты». В нашем примере нашлась та же заметка. Сверьте имя клиента и содержание, особенно если в списке несколько похожих записей.",
        details_en="Try «как Иван любит отчёты» (how Ivan likes reports). Here the same note appears. Check the customer’s name and the text, especially when several results look similar.",
    )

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
        details="По запросу «марсианские переговоры» записей нет. Такое бывает и из-за опечатки. Проверьте название банка, сократите запрос до одного слова или попробуйте фамилию клиента.",
        details_en="A search for ‘Martian negotiations’ returns no records. A typo can also lead to an empty list. Check the bank, shorten the query or try the customer’s surname.",
    )

    # Шаг 5. Возврат к ленте — память на месте
    await notes_page.locator(".mobile-toolbar-search-row button").first.click()
    await expect(search_input).to_be_hidden()
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Вернитесь к заметкам",
        page,
        screenshot_name="memory-feed-restored",
        focus=None,
        label_en="Return to your notes",
        details="**Демонстрация результата.** Нажмите крестик слева от строки поиска. В «Ежедневнике» снова видна карточка с пожеланиями Ивана.\n\n**Итог.** Вы нашли нужную запись и закрыли поиск. Сами заметки остались без изменений.",
        details_en="**Result demonstration.** Tap the cross to the left of the search field. Ivan’s preferences appear in the feed again.\n\n**Summary.** You found the record and closed the search. The notes remain unchanged.",
    )
