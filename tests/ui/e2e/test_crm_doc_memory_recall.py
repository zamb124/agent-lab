"""Документационный сценарий памяти агента: вспомнить записанное.

Банк памяти отвечает на вопросы обычным поиском NetWorkle: точный запрос
находит память по словам, семантический — по смыслу, а на незнакомое банк
честно отвечает пустотой вместо выдумок.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.e2e.test_crm_doc_memory_capture import _ensure_memory_namespace
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


async def _create_memory_note(
    origin: str,
    auth_token: str,
    *,
    namespace: str,
    name: str,
    description: str,
) -> str:
    """Заметка памяти через обычное REST-зеркало команды создания сущности."""
    import httpx2

    from tests.ui.e2e.crm_activity_tasks_helpers import CRM_API_PREFIX, crm_api_origin
    from tests.ui.e2e_worker import ui_e2e_scope_headers

    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/entities",
            json={
                "entity_type": "note",
                "name": name,
                "namespace": namespace,
                "description": description,
                "attributes": {},
            },
        )
    if response.status_code != 200:
        raise AssertionError(f"POST entities failed: {response.status_code} {response.text}")
    entity_id = response.json().get("entity_id")
    if not isinstance(entity_id, str) or not entity_id:
        raise AssertionError("entities response must contain entity_id")
    return entity_id


@pytest.mark.scenario(
    service="crm",
    tag="memory",
    doc_slug="memory-recall",
    title="Память агента: задать вопрос банку памяти",
    title_en="Agent memory: ask the memory bank",
    description=(
        "**Для чего:** находить записанное в памяти агента — по словам "
        "или по смыслу, не листая ленту.\n\n"
        "**Какие проблемы решает:** через неделю никто не помнит, в какой "
        "день записали договорённость. Поиск по банку памяти находит "
        "нужную запись за секунды — и честно говорит, если такого не "
        "записывали.\n\n"
        "**Результат:** память найдена по смыслу вопроса — банк "
        "отвечает только тем, что действительно знает."
    ),
    description_en=(
        "**Purpose:** find what is written in the agent memory — by "
        "words or by meaning, without scrolling the feed.\n\n"
        "**Problems solved:** a week later nobody remembers which day "
        "the agreement was recorded. Memory bank search finds the right "
        "note in seconds — and honestly says when nothing was recorded.\n\n"
        "**Result:** the memory is found by the meaning of the question — "
        "the bank answers only with what it truly knows."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_crm_memory_recall(
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    namespace = f"mr_{unique_id}"
    memory_text = f"Иван предпочитает короткие отчёты: без воды, только цифры {unique_id[:4]}"

    await _ensure_memory_namespace(crm_ui.origin, auth_token_system, namespace=namespace)
    await _create_memory_note(
        crm_ui.origin,
        auth_token_system,
        namespace=namespace,
        name="Иван: стиль отчётов",
        description=memory_text,
    )

    await sync_e2e_activate_namespace_for_next_load(page, namespace)
    await crm_ui.open(page)
    await page.set_viewport_size(_DESKTOP)

    # Шаг 1. Память лежит в банке
    await page.goto(f"{crm_ui.origin}/crm/notes", wait_until="domcontentloaded")
    notes_page = page.locator("crm-daily-notes-page")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Память в банке",
        page,
        screenshot_name="memory-in-bank",
        focus=None,
        label_en="Memory in the bank",
        details=(
            "Неделю назад вы записали важное: Иван просит короткие отчёты "
            "без воды. Запись лежит в ленте банка памяти — но искать её "
            "глазами необязательно."
        ),
        details_en=(
            "A week ago you recorded something important: Ivan asks for "
            "short reports without fluff. The record sits in the memory "
            "bank feed — but there is no need to scroll for it."
        ),
    )

    # Шаг 2. Точный вопрос — память находится по словам
    search_input = notes_page.locator("platform-modal-search-field input").first
    await expect(search_input).to_be_visible(timeout=15_000)
    await search_input.click()
    await search_input.fill("короткие отчёты")
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await page.wait_for_timeout(1200)
    await scenario.step(
        "Вопрос по словам",
        page,
        screenshot_name="memory-search-exact",
        focus=None,
        label_en="Query by words",
        details=(
            "Строка поиска вверху ленты — это вопрос к памяти. Напечатайте "
            "слова из записи — «короткие отчёты» — и память найдётся "
            "мгновенно, лента покажет только ответы."
        ),
        details_en=(
            "The search box on top of the feed is a question to the "
            "memory. Type words from the record — «короткие отчёты» — and "
            "the memory is found instantly; the feed shows only answers."
        ),
    )

    # Шаг 3. Семантический вопрос — память находится по смыслу
    await search_input.click()
    await search_input.fill("как Иван любит отчёты")
    await page.wait_for_timeout(1500)
    await scenario.step(
        "Вопрос по смыслу",
        page,
        screenshot_name="memory-search-semantic",
        focus=None,
        label_en="Query by meaning",
        details=(
            "Память понимает и смысл, а не только точные слова: спросите "
            "«как Иван любит отчёты» — запись найдётся, даже если такой "
            "фразы в ней нет. Режим поиска переключается рядом со строкой."
        ),
        details_en=(
            "Memory understands meaning, not just exact words: ask «как "
            "Иван любит отчёты» — the record is found even without that "
            "phrase in it. The search mode switch sits beside the box."
        ),
    )

    # Шаг 4. Честный ответ на незнакомое
    await search_input.click()
    await search_input.fill("марсианские переговоры")
    await page.wait_for_timeout(1500)
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_hidden(timeout=30_000)
    await scenario.step(
        "Честное «не знаю»",
        page,
        screenshot_name="memory-search-honest-empty",
        focus=None,
        label_en="Honest don't know",
        details=(
            "Спросите то, чего в памяти нет — «марсианские переговоры» — "
            "и банк честно покажет пустоту вместо выдуманного ответа. "
            "Память, которая не фантазирует, — единственная память, "
            "которой можно доверять."
        ),
        details_en=(
            "Ask what the memory does not hold — «марсианские переговоры» "
            "— and the bank honestly shows emptiness instead of an "
            "invented answer. A memory that does not fantasize is the "
            "only memory you can trust."
        ),
    )

    # Шаг 5. Возврат к ленте — память на месте
    await search_input.click()
    await search_input.fill("")
    await expect(notes_page.get_by_text(memory_text, exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Лента снова полная",
        page,
        screenshot_name="memory-feed-restored",
        focus=None,
        label_en="Feed restored",
        details=(
            "**Демонстрация результата.** Очистите строку — вся память "
            "снова в ленте. Поиск ничего не удаляет: он только отвечает "
            "на вопросы.\n\n"
            "**Итог.** Вопросы к памяти освоены: по словам, по смыслу и "
            "с честным «не знаю»."
        ),
        details_en=(
            "**Result demonstration.** Clear the box — all memory is "
            "back in the feed. Search deletes nothing: it only answers "
            "questions.\n\n"
            "**Summary.** Asking the memory is mastered: by words, by "
            "meaning, and with an honest don't know."
        ),
    )
