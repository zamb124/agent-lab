"""Документационный сценарий памяти агента: захват первой заметки.

Банк памяти — обычное пространство NetWorkle из шаблона «Память агента»:
первая заметка пишется в пустой банк, датируется и ложится в ленту —
честная витрина захвата на живом стеке.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.networkle_activity_tasks_helpers import networkle_api_ensure_namespace
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.mark.scenario(
    service="networkle",
    tag="memory",
    doc_slug="memory-first-note",
    title="Как добавить заметку в банк памяти",
    title_en="Add a note to a memory bank",
    description=(
        "**Для чего:** Сохраните первый факт о клиенте и проверьте, как он выглядит в памяти агента.\n\n"
        "**Какие проблемы решает:** Коллеги смогут найти договорённость, даже если не участвовали в "
        "переписке с клиентом.\n\n"
        "**Результат:** В банке компании появится заметка с заголовком, текстом и датой."
    ),
    description_en=(
        "**Purpose:** Save a customer detail and check how it appears in agent memory.\n\n"
        "**Problems solved:** Colleagues can find the agreement even if they were not part of the "
        "conversation.\n\n"
        "**Result:** Your team will have a dated note with a clear title and the customer’s request."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_networkle_memory_first_note(
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    namespace = f"clients-{unique_id[:5]}"
    note_text = "Иван предпочитает короткие отчёты. Просит указывать только цифры и сроки."

    await networkle_api_ensure_namespace(networkle_ui.origin, auth_token_system, namespace=namespace, template_id="agent_memory")
    await sync_e2e_activate_namespace_for_next_load(page, namespace)
    await networkle_ui.open(page)
    await page.set_viewport_size(_DESKTOP)

    # Шаг 1. Пустой банк памяти — честная встреча вместо чистого листа
    await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
    notes_page = page.locator("networkle-daily-notes-page")
    await expect(notes_page).to_be_visible(timeout=60_000)
    create_btn = notes_page.locator(".cta-btn").first
    await expect(create_btn).to_be_visible(timeout=15_000)
    await expect(page.locator("networkle-daily-notes-page .cards-scroll")).to_have_attribute(
        "aria-busy", "false", timeout=30_000,
    )
    await scenario.step(
        "Откройте банк компании",
        page,
        screenshot_name="memory-empty-bank",
        focus=create_btn,
        label_en="Open your company bank",
        details="В NetWorkle выберите нужный банк в списке пространств слева. Перейдите в «Все заметки» и нажмите «Добавить заметку». Для этого у вас должны быть права на запись.",
        details_en="In NetWorkle, choose the bank from the workspace list on the left. Go to All notes and select Add note. You need permission to write to this bank.",
    )

    # Шаг 2. Открываем редактор первой памяти
    await create_btn.click()
    note_page = page.locator("networkle-note-page")
    await expect(note_page).to_be_visible(timeout=30_000)
    editor = note_page.locator("platform-markdown-editor")
    await expect(editor).to_be_visible(timeout=30_000)
    await scenario.step(
        "Дайте заметке понятное название",
        page,
        screenshot_name="memory-editor-open",
        focus=note_page.locator(".title-input"),
        label_en="Choose a useful title",
        details="В поле «Название заметки» укажите, о ком и о чём речь. Заголовок «Как Ивану отправлять отчёты» поможет отличить эту запись от других заметок о клиенте.",
        details_en="Use the title to identify the person and topic. ‘How to send reports to Ivan’ will stand out among other notes about the customer.",
    )

    # Шаг 3. Пишем память словами разговора
    note_title = "Как Ивану отправлять отчёты"
    await note_page.locator(".title-input").fill(note_title)
    await note_page.locator(".title-input").press("Enter")
    await expect(editor.locator(".cm-content")).to_be_focused()
    await page.keyboard.type(note_text)
    await expect(note_page.locator(".title-input")).to_have_value(note_title)
    await scenario.step(
        "Запишите договорённость",
        page,
        screenshot_name="memory-editor-typed",
        focus=editor,
        label_en="Write down the agreement",
        details="В поле «Текст заметки» запишите просьбу клиента своими словами. Укажите конкретные детали. Иван просит короткие отчёты, в которых есть только цифры и сроки. Нажмите «Создать заметку».",
        details_en="In the note body, describe the customer’s request in your own words. Include the details that matter. Ivan wants short reports with figures and deadlines only. Select Create note.",
    )

    # Перезагрузка не должна публиковать или терять незавершённую заметку.
    await expect(note_page.locator(".editor-footer")).to_contain_text("Черновик сохранён")
    await page.reload(wait_until="domcontentloaded")
    await expect(note_page.locator(".title-input")).to_have_value(note_title, timeout=30_000)
    await expect(editor.locator(".cm-content")).to_contain_text(note_text, timeout=20_000)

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
        note_page.locator("networkle-note-card-view h1.title")
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте сохранённый текст",
        page,
        screenshot_name="memory-note-saved",
        focus=note_page.locator("networkle-note-card-view h1.title"),
        label_en="Check the saved text",
        details="Откроется карточка заметки. Сверьте заголовок и текст с договорённостью. Нажмите на заголовок или текст, чтобы сразу внести правку.",
        details_en="The note opens in a separate view. Compare the title and text with the original agreement. Select the title or body to make a correction directly.",
    )

    # Правка на месте и проверка сохранённых данных после полной перезагрузки.
    await note_page.locator("article.markdown").click()
    await expect(editor.locator(".cm-content")).to_be_focused()
    await page.keyboard.press("Control+End")
    addition = " Отправить в пятницу."
    await page.keyboard.insert_text(addition)
    await expect(editor.locator(".cm-content")).to_contain_text(addition.strip())
    await expect(note_page.get_by_role("status").filter(has_text="Сохранено")).to_be_visible(timeout=15_000)
    await scenario.step(
        "Дополните заметку",
        page,
        screenshot_name="memory-inline-saved",
        focus=editor,
        label_en="Add a detail to the note",
        details="Нажмите на текст и допишите срок отправки. Дождитесь отметки «Сохранено».",
        details_en="Click the text and add the deadline. Wait for the Saved indicator.",
    )
    await page.reload(wait_until="domcontentloaded")
    await expect(note_page.locator("article.markdown")).to_contain_text(note_text + addition, timeout=30_000)

    # Шаг 6. Память в ленте банка
    await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await expect(notes_page.get_by_text(note_text, exact=False)).to_be_visible(timeout=30_000)
    await expect(notes_page.get_by_text(addition.strip(), exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Вернитесь в «Все заметки»",
        page,
        screenshot_name="memory-in-feed",
        focus=notes_page.get_by_text(note_text, exact=False),
        label_en="Return to All notes",
        details="**Демонстрация результата.** Откройте список заметок. В карточке видны заголовок и просьба Ивана. Если запись пропала из вида, проверьте выбранное пространство и диапазон дат.\n\n**Итог.** Договорённость сохранена в банке. Теперь её можно найти по словам «короткие отчёты».",
        details_en="**Result demonstration.** The list shows the title and Ivan’s request. If you cannot see it, check the workspace and date range.\n\n**Summary.** The agreement is in the bank. Search for ‘short reports’ to find it later.",
    )
