"""Документационный сценарий памяти агента: захват первой заметки.

Банк памяти — обычное пространство NetWorkle из шаблона «Память агента»:
первая заметка пишется в пустой банк, датируется и ложится в ленту —
честная витрина захвата на живом стеке.
"""

from __future__ import annotations

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.crm_activity_tasks_helpers import (
    CRM_API_PREFIX,
    crm_api_origin,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


async def _ensure_memory_namespace(origin: str, auth_token: str, *, namespace: str) -> None:
    """Пространство памяти из шаблона agent_memory — обычный namespace графа."""
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/namespaces",
            json={
                "name": namespace,
                "description": "Память агента: факты, наблюдения, mental models.",
                "template_id": "agent_memory",
            },
        )
    if response.status_code not in (200, 201, 409):
        raise AssertionError(
            f"POST namespaces(agent_memory) failed: {response.status_code} {response.text}"
        )


@pytest.mark.scenario(
    service="crm",
    tag="memory",
    doc_slug="memory-first-note",
    title="Память агента: первая заметка в пустом банке",
    title_en="Agent memory: first note in an empty bank",
    description=(
        "**Для чего:** научить агента помнить важное — предпочтения "
        "людей, договорённости, числа — не отдельным сервисом, а обычными "
        "записями в пространстве памяти.\n\n"
        "**Какие проблемы решает:** факты из разговоров с агентом теряются "
        "между сессиями. Заметка в банке памяти — обычная запись графа: "
        "её можно датировать, связать с людьми и найти потом.\n\n"
        "**Результат:** первая память сохранена и видна в ленте — банк "
        "начал наполняться."
    ),
    description_en=(
        "**Purpose:** teach the agent to remember what matters — "
        "people's preferences, agreements, numbers — not via a separate "
        "service, but as ordinary records in the memory space.\n\n"
        "**Problems solved:** facts from conversations with the agent "
        "get lost between sessions. A note in the memory bank is an "
        "ordinary graph record: it can be dated, linked to people, and "
        "found later.\n\n"
        "**Result:** the first memory is saved and visible in the feed — "
        "the bank has started filling up."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_crm_memory_first_note(
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    namespace = f"m_{unique_id}"
    note_text = f"Иван предпочитает короткие отчёты: просил без воды, только цифры. {unique_id[:4]}"

    await _ensure_memory_namespace(crm_ui.origin, auth_token_system, namespace=namespace)
    await sync_e2e_activate_namespace_for_next_load(page, namespace)
    await crm_ui.open(page)
    await page.set_viewport_size(_DESKTOP)

    # Шаг 1. Пустой банк памяти — честная встреча вместо чистого листа
    await page.goto(f"{crm_ui.origin}/crm/notes", wait_until="domcontentloaded")
    notes_page = page.locator("crm-daily-notes-page")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await scenario.step(
        "Пустой банк памяти",
        page,
        screenshot_name="memory-empty-bank",
        focus=None,
        label_en="Empty memory bank",
        details=(
            "Пространство «Память агента» создано — и честно встречает "
            "пустотой: заметок пока нет, но есть понятные подсказки, что "
            "делать дальше. Сверху — выбор периода, диктовка голосом и "
            "кнопка «Добавить заметку»."
        ),
        details_en=(
            "The Agent memory space is created — and honestly greets you "
            "with emptiness: no notes yet, but clear hints on what to do "
            "next. On top — a period picker, voice dictation, and the "
            "Add note button."
        ),
    )

    # Шаг 2. Открываем редактор первой памяти
    create_btn = notes_page.locator(".cta-btn").first
    await expect(create_btn).to_be_visible(timeout=15_000)
    await create_btn.click()
    note_page = page.locator("crm-note-page")
    await expect(note_page).to_be_visible(timeout=30_000)
    editor = note_page.locator("platform-markdown-editor")
    await expect(editor).to_be_visible(timeout=30_000)
    await scenario.step(
        "Редактор первой памяти",
        page,
        screenshot_name="memory-editor-open",
        focus=None,
        label_en="First memory editor",
        details=(
            "Редактор памяти — обычный редактор заметок: заголовок, текст "
            "с разметкой, дата, метки. Никакой особой «памятной» формы — "
            "память пишется как любая запись."
        ),
        details_en=(
            "The memory editor is the ordinary note editor: title, "
            "marked-up text, date, tags. No special memory form — memory "
            "is written like any record."
        ),
    )

    # Шаг 3. Пишем память словами разговора
    note_title = "Иван: стиль отчётов"
    await note_page.locator(".title-input").fill(note_title)
    await editor.locator("[contenteditable], textarea, .pm-editor").first.click()
    await page.keyboard.type(note_text)
    await scenario.step(
        "Пишем память",
        page,
        screenshot_name="memory-editor-typed",
        focus=None,
        label_en="Writing the memory",
        details=(
            "Пишите память своими словами — как сказали бы коллеге. "
            "Ссылки на людей и записи вставляются через «@»: память "
            "сразу связывается с графом."
        ),
        details_en=(
            "Write the memory in your own words — as you would tell a "
            "colleague. Links to people and records are inserted via @: "
            "the memory connects to the graph right away."
        ),
    )

    # Шаг 4. Сохраняем — память родилась
    save_btn = note_page.locator("button.pill-btn").last
    await expect(save_btn).to_be_enabled(timeout=10_000)
    await save_btn.click()
    await expect(note_page.get_by_text(note_text, exact=False)).to_be_visible(timeout=30_000)
    # Ждём конца загрузки карточки: спиннер уходит, markdown отрендерен
    await expect(
        note_page.locator("platform-empty-state[loading]")
    ).to_have_count(0, timeout=30_000)
    await expect(
        note_page.locator("crm-note-card-view h1.title")
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Память сохранена",
        page,
        screenshot_name="memory-note-saved",
        focus=None,
        label_en="Memory saved",
        details=(
            "Сохранённая память открывается в режиме чтения: дата "
            "проставлена, рядом панель AI-резюме — платформа готова "
            "осмыслить память и связать её с графом."
        ),
        details_en=(
            "The saved memory opens in read mode: the date is set, and "
            "the AI summary panel is beside — the platform is ready to "
            "reason over the memory and link it into the graph."
        ),
    )

    # Шаг 5. Память в ленте банка
    await page.goto(f"{crm_ui.origin}/crm/notes", wait_until="domcontentloaded")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await expect(notes_page.get_by_text(note_text, exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Память в ленте банка",
        page,
        screenshot_name="memory-in-feed",
        focus=None,
        label_en="Memory in the bank feed",
        details=(
            "**Демонстрация результата.** Первая память лежит в ленте за "
            "свою дату — банк больше не пуст. Дальше её можно связать с "
            "людьми, разобрать AI-анализом и найти вопросом.\n\n"
            "**Итог.** Захват памяти освоен; переходите к вопросам к памяти."
        ),
        details_en=(
            "**Result demonstration.** The first memory sits in the feed "
            "under its date — the bank is no longer empty. Next you can "
            "link it to people, run AI analysis, and query it.\n\n"
            "**Summary.** Memory capture is mastered; continue to asking "
            "the memory."
        ),
    )
