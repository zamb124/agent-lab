"""Документационные сценарии NetWorkle: заметки и AI-предложения.

Маршруты пользователя: дневник заметок и очередь фоновых
AI-предложений пространства.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from core.clients.redis_client import RedisClient
from core.test_scope import TEST_SCOPE_STATIC_E2E
from core.types import JsonObject
from tests.fixtures.llm_runtime import SeedMockLLM, mock_llm_queue
from tests.fixtures.networkle_test_setup import SuggestTick
from tests.ui.e2e.networkle_activity_tasks_helpers import (
    networkle_api_create_entity,
    networkle_api_ensure_entity_type,
    networkle_api_ensure_namespace,
    networkle_api_list_suggests,
    networkle_api_origin,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.mark.scenario(
    service="networkle",
    tag="notes",
    doc_slug="daily-notes",
    title="Как сохранить итоги звонка и найти их по дате встречи",
    title_en="Save a call summary and find it by meeting date",
    description=(
        "**Для чего:** Запишите условия заказа в ежедневник и приложите файл поставщика.\n\n"
        "**Какие проблемы решает:** Вчера вы договорились о скидке по телефону, а условия оплаты пришли отдельным файлом. "
        "Сохраните их вместе, чтобы перед оплатой не искать переписку.\n\n"
        "**Результат:** Под датой звонка в ленте появится заметка с тегом и вложением."
    ),
    description_en=(
        "**Goal.** Record the order terms in your notebook and attach the supplier’s file.\n\n"
        "**Problem.** You agreed on a discount yesterday by phone. The supplier sent payment terms "
        "in a separate file. Keep both together so you can check them before paying.\n\n"
        "**Result.** Your feed will show the tagged note and its attachment under the date of the call."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_networkle_daily_notes(
    networkle_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    note_text = f"Согласовали с поставщиком скидку 10% на заказ № {unique_id[:4]}."

    await networkle_ui.open(page)
    await page.set_viewport_size(_DESKTOP)

    _ = await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
    notes_page = page.locator("networkle-daily-notes-page")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await expect(notes_page.locator(".summary-panel")).to_be_visible(timeout=30_000)
    await expect(notes_page.locator(".cards-scroll")).to_have_attribute(
        "aria-busy", "false", timeout=30_000
    )
    await expect(notes_page.locator('platform-empty-state[icon="warning"]')).to_have_count(0)
    await scenario.step(
        "Откройте ежедневник",
        page,
        screenshot_name="notes-feed",
        focus=None,
        label_en="Open your notebook",
        details="В разделе «Ежедневные заметки» нажмите «Добавить заметку». Откроется пустая страница.",
        details_en="Open Daily notes and select Add note. A blank page opens.",
    )

    create_btn = notes_page.locator(".cta-btn").first
    await expect(create_btn).to_be_visible(timeout=15_000)
    await create_btn.click()

    note_page = page.locator("networkle-note-page")
    await expect(note_page).to_be_visible(timeout=30_000)
    editor = note_page.locator("platform-markdown-editor")
    await expect(editor).to_be_visible(timeout=30_000)
    await editor.locator("[contenteditable], textarea, .pm-editor").first.click()
    await page.keyboard.type(note_text)
    async with page.expect_file_chooser() as picker:
        await note_page.locator(".attach-files").click()
    await (await picker.value).set_files(
        {"name": "Условия.txt", "mimeType": "text/plain", "buffer": "Срок оплаты — 14 дней.".encode()}
    )
    attachment = note_page.locator(".field-pill-file-ref-open").filter(has_text="Условия.txt")
    await expect(attachment).to_be_visible(timeout=30_000)
    await scenario.step(
        "Запишите скидку и прикрепите условия оплаты",
        page,
        screenshot_name="note-editor",
        focus=None,
        label_en="Record the discount and attach the payment terms",
        details=(
            "Введите размер скидки и номер заказа. Заголовок можно пропустить. "
            "Нажмите на скрепку и выберите файл поставщика. Когда увидите его имя, нажмите «Создать заметку»."
        ),
        details_en=(
            "Type the discount and order number. You can leave the title blank. "
            "Select the paperclip and choose the supplier’s file. Once the filename appears, select Create note."
        ),
    )

    save_btn = note_page.locator("button.pill-btn").last
    await expect(save_btn).to_be_enabled(timeout=10_000)
    await save_btn.click()
    await expect(note_page.locator(".markdown")).to_have_text(note_text, timeout=30_000)
    await expect(attachment).to_be_visible(timeout=30_000)
    # Дату и теги меняем прямо в карточке. Повторное чтение проверяет ответ сервера.
    fields = note_page.locator(".note-fields")
    day = fields.locator("button.trigger")
    original = await day.inner_text()
    await day.click()
    await fields.locator(".day-btn.selected").press("ArrowLeft")
    await fields.locator('.day-btn[tabindex="0"]').press("Enter")
    await expect(day).not_to_have_text(original)
    selected = await day.inner_text()
    tag = fields.locator("input.tag-input")
    await tag.fill("Встреча")
    await tag.press("Enter")
    await expect(fields.get_by_role("status")).to_be_hidden(timeout=15_000)
    _ = await page.reload(wait_until="domcontentloaded")
    await expect(day).to_have_text(selected, timeout=30_000)
    await expect(fields.locator(".tag-label")).to_have_text("Встреча")
    await expect(note_page.locator(".markdown")).to_have_text(note_text)
    await expect(attachment).to_be_visible(timeout=30_000)
    await scenario.step(
        "Выберите день звонка и добавьте тег",
        page,
        screenshot_name="note-saved",
        focus=None,
        label_en="Choose the date of the call and add a tag",
        details=(
            "Нажмите на дату под заголовком и выберите вчерашний день. Введите тег «Встреча» и нажмите Enter. "
            "Изменения сохранятся автоматически. Текст и вложение останутся в заметке."
        ),
        details_en=(
            "Select the date under the title and choose yesterday. Type a tag and press Enter. "
            "The note saves automatically and keeps its text and attachment."
        ),
    )

    _ = await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
    await expect(notes_page).to_be_visible(timeout=60_000)
    await expect(notes_page.get_by_text(note_text, exact=False)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте запись за вчера",
        page,
        screenshot_name="note-in-feed",
        focus=None,
        label_en="Check yesterday’s entry",
        details=(
            "**Демонстрация результата.** Вернитесь в ежедневник. Под заголовком «Вчера» найдите строку со скидкой. Рядом с тегом видна скрепка с числом файлов.\n\n"
            "**Итог.** Когда придёт счёт, откройте запись за день звонка и сверьте сумму с условиями поставщика."
        ),
        details_en=(
            "**Result demonstration.** Return to the notebook. Under Yesterday, find the discount. The paperclip next to the tag shows the attachment count.\n\n"
            "**Summary.** When the invoice arrives, open the note for the day of the call to check it against the supplier’s terms."
        ),
    )


@pytest.mark.scenario(
    service="networkle",
    tag="entities",
    doc_slug="suggests-quick-add",
    title="AI-предложения: применить разбор заметки одной кнопкой",
    title_en="AI suggestions: apply a note breakdown in one click",
    description=(
        "**Для чего:** Проверьте предложение ИИ и выберите, какие сведения перенести в картотеку.\n\n"
        "**Какие проблемы решает:** после анализа заметки её черновик может остаться неприменённым — "
        "записи не появятся в картотеке. Очередь AI-предложений показывает такие случаи и позволяет "
        "применить или скрыть каждый.\n\n"
        "**Результат:** черновик применён — записи из заметки появились в картотеке, а предложение "
        "закрылось."
    ),
    description_en=(
        "**Purpose:** Review an AI suggestion and decide what to add to your records.\n\n"
        "**Problems solved:** after a note analysis its draft may stay unapplied — records never "
        "reach the card index. The AI suggestions queue surfaces these cases and lets you apply or "
        "dismiss each.\n\n"
        "**Result:** the draft is applied — records from the note appear in the card index, and the "
        "suggestion is closed."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240, func_only=True)
async def test_networkle_suggests_quick_add_scenario(
    suggest_tick: SuggestTick,
    scenario: ScenarioRecorder,
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    namespace = f"s_{unique_id}"
    note_name = f"Заметка о встрече {unique_id[:6]}"
    contact_name = f"Пётр Сидоров {unique_id[:6]}"

    await networkle_api_ensure_namespace(networkle_ui.origin, auth_token_system, namespace=namespace)
    await networkle_api_ensure_entity_type(
        networkle_ui.origin,
        auth_token_system,
        type_id="contact",
        name="Контакт",
        namespace=namespace,
    )
    _ = await networkle_api_create_entity(
        networkle_ui.origin,
        auth_token_system,
        entity_type="note",
        name=note_name,
        namespace=namespace,
        attributes={
            "ai_analysis_draft": {
                "draft_version": 1,
                "updated_at": datetime.now(UTC).isoformat(),
                "entities": [
                    {
                        "draft_entity_id": "d1",
                        "entity_type": "contact",
                        "name": contact_name,
                    }
                ],
                "relationships": [],
            }
        },
    )

    summary = await suggest_tick(namespace)
    assert summary["missed_entity_created"] == 1
    pending = await networkle_api_list_suggests(
        networkle_ui.origin, auth_token_system, namespace=namespace, status="pending",
    )
    assert any(item.get("suggest_type") == "missed_entity" for item in pending)

    await sync_e2e_activate_namespace_for_next_load(page, namespace)
    await networkle_ui.open(page)
    await page.set_viewport_size(_DESKTOP)
    _ = await page.goto(f"{networkle_ui.origin}/networkle/suggests", wait_until="domcontentloaded")
    suggests_page = page.locator("networkle-suggests-page")
    await expect(suggests_page).to_be_visible(timeout=60_000)
    await expect(
        suggests_page.get_by_text(re.compile("Неприменённый AI-черновик|Unapplied AI draft")).first
    ).to_be_visible(timeout=60_000)
    await scenario.step(
        "Очередь AI-предложений",
        page,
        screenshot_name="suggests-queue",
        focus=None,
        label_en="AI suggestions queue",
        details=(
            "Раздел «AI-предложения» собирает фоновые находки платформы: "
            "неприменённые черновики разбора заметок и возможные дубли "
            "записей. У каждого предложения — две кнопки: «Применить» "
            "и «Скрыть»."
        ),
        details_en=(
            "The AI suggestions section collects the platform's "
            "background findings: unapplied note-analysis drafts and "
            "possible record duplicates. Each suggestion has two "
            "buttons: Apply and Dismiss."
        ),
    )

    resolve_button = suggests_page.get_by_role(
        "button", name=re.compile("^Применить$|^Apply$")
    ).first
    await expect(resolve_button).to_be_visible(timeout=30_000)
    await resolve_button.click()
    confirm = page.locator("platform-confirm-modal")
    await expect(confirm).to_be_visible(timeout=30_000)
    await scenario.step(
        "Подтверждение применения",
        page,
        screenshot_name="suggest-resolve-confirm",
        focus=None,
        label_en="Apply confirmation",
        details=(
            "Перед применением платформа показывает, что именно будет "
            "сделано: черновик заметки развернётся в записи картотеки."
        ),
        details_en=(
            "Before applying, the platform shows exactly what will "
            "happen: the note draft unfolds into card-index records."
        ),
    )
    confirm_button = confirm.get_by_role("button", name=re.compile("^Применить$|^Apply$"))
    await expect(confirm_button).to_be_visible(timeout=10_000)
    await confirm_button.click()

    deadline = asyncio.get_event_loop().time() + 60
    resolved = False
    while asyncio.get_event_loop().time() < deadline:
        resolved_items = [
            item
            for item in await networkle_api_list_suggests(
                networkle_ui.origin,
                auth_token_system,
                namespace=namespace,
                status="resolved",
            )
            if item.get("suggest_type") == "missed_entity"
        ]
        if resolved_items:
            resolved = True
            break
        await asyncio.sleep(2)
    if not resolved:
        raise AssertionError("missed_entity suggest was not resolved")

    _ = await page.goto(f"{networkle_ui.origin}/networkle/entities", wait_until="domcontentloaded")
    entities_page = page.locator("networkle-entities-page")
    await expect(entities_page).to_be_visible(timeout=60_000)
    await expect(entities_page.get_by_text(contact_name, exact=False).first).to_be_visible(
        timeout=60_000
    )
    await scenario.step(
        "Проверьте предложение перед применением",
        page,
        focus=None,
        screenshot_name="checkpoint-1",
        label_en="Review the suggestion before applying",
        details="Прочитайте, какую запись платформа создаст из заметки. Это помогает не добавлять ошибочный черновик в картотеку.",
        details_en="Review which record the platform will create from the note. This prevents an incorrect draft from entering the card index.",
    )
    await scenario.step(
        "Записи из черновика в картотеке",
        page,
        screenshot_name="suggest-applied-entity",
        focus=None,
        label_en="Draft records in the card index",
        details=(
            "**Демонстрация результата.** Проверьте в картотеке записи из выбранного черновика.\n\n"
            "**Итог.** Откройте карточку, если хотите дополнить данные."
        ),
        details_en=(
            "**Result demonstration.** Check the records created from the selected draft.\n\n"
            "**Summary.** Open a record to add more information."
        ),
    )


@pytest.fixture
async def note_analysis_queue(platform_redis_client: RedisClient) -> AsyncIterator[SeedMockLLM]:
    """The note command arrives over WebSocket without the browser's HTTP scope header."""
    async with mock_llm_queue(platform_redis_client, TEST_SCOPE_STATIC_E2E) as seed:
        yield seed


@pytest.mark.scenario(
    service="networkle",
    tag="notes",
    doc_slug="ai-note-analysis",
    title="AI-разбор заметки: записи и связи из текста",
    title_en="AI note analysis: records and links from text",
    description=(
        "**Для чего:** Разберите заметку о встрече и проверьте, какие контакты и связи распознал ИИ.\n\n"
        "**Какие проблемы решает:** В одной заметке могут быть имена нескольких участников и "
        "договорённости с разными компаниями. Проверьте, кого ИИ предлагает связать с каждой "
        "компанией.\n\n"
        "**Результат:** из заметки созданы записи и связи, заметка получила AI-резюме."
    ),
    description_en=(
        "**Purpose:** Analyze a meeting note and check the contacts and links AI found.\n\n"
        "**Problems solved:** One note may mention several people and companies. Check which people "
        "AI matched to each company.\n\n"
        "**Result:** records and links were created from the note, and the note got an AI summary."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_networkle_ai_note_analysis_scenario(
    scenario: ScenarioRecorder,
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    note_analysis_queue: SeedMockLLM,
) -> None:
    page = ui_page_system
    namespace = f"e_{unique_id}"
    note_title = f"Встреча с «Альфа-Логистик» {unique_id[:6]}"
    contact_name = f"Антон Верников {unique_id[:6]}"

    await networkle_api_ensure_namespace(networkle_ui.origin, auth_token_system, namespace=namespace)
    note_id = await networkle_api_create_entity(
        networkle_ui.origin,
        auth_token_system,
        entity_type="note",
        name=note_title,
        namespace=namespace,
        attributes={},
    )
    # Текст заметки — то, что разберёт AI.
    description = (
        "Встретились с Антоном Верниковым из «Альфа-Логистик». "
        "Обсудили поставку в марте: он подтвердил скидку 12% и прислал "
        "спецификацию. Договорились созвониться в пятницу."
    )
    async with httpx2.AsyncClient(
        base_url=networkle_api_origin(networkle_ui.origin),
        cookies={"auth_token": auth_token_system},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        upd = await client.put(f"/networkle/api/v1/entities/{note_id}", json={"description": description})
        if upd.status_code != 200:
            raise AssertionError(f"PUT note failed: {upd.status_code} {upd.text}")

    ai_payload = json.dumps(
        {
            "note": {
                "entity_type": "note",
                "name": note_title,
                "description": "Встреча с поставщиком: скидка 12%, спецификация, созвон в пятницу.",
                "attributes": {},
                "confidence": 0.92,
            },
            "entities": [
                {
                    "entity_type": "contact",
                    "name": contact_name,
                    "description": "Менеджер «Альфа-Логистик» по оптовым поставкам",
                    "attributes": {"role": "менеджер"},
                    "confidence": 0.9,
                },
                {
                    "entity_type": "organization",
                    "name": f"Альфа-Логистик {unique_id[:6]}",
                    "description": "Поставщик логистических услуг",
                    "attributes": {},
                    "confidence": 0.88,
                },
            ],
            "relationships": [
                {
                    "source_type": "note",
                    "source_name": note_title,
                    "target_type": "contact",
                    "target_name": contact_name,
                    "relationship_type": "mentions",
                    "weight": 1.0,
                    "confidence": 0.9,
                },
                {
                    "source_type": "contact",
                    "source_name": contact_name,
                    "target_type": "organization",
                    "target_name": f"Альфа-Логистик {unique_id[:6]}",
                    "relationship_type": "belongs_to",
                    "weight": 1.0,
                    "confidence": 0.9,
                },
            ],
            "metadata": {
                "dates_mentioned": [],
                "places_mentioned": [],
                "key_topics": ["поставка", "скидка"],
            },
            "attachment_summaries": [],
        }
    )
    response: JsonObject = {"type": "text", "content": ai_payload}
    await note_analysis_queue([response] * 6)

    await sync_e2e_activate_namespace_for_next_load(page, namespace)
    await networkle_ui.open(page)
    await page.set_viewport_size(_DESKTOP)
    _ = await page.goto(f"{networkle_ui.origin}/networkle/notes/{note_id}", wait_until="domcontentloaded")
    note_page = page.locator("networkle-note-page")
    await expect(note_page).to_be_visible(timeout=60_000)
    await expect(note_page.get_by_text(note_title, exact=False).first).to_be_visible(timeout=60_000)
    await scenario.step(
        "Заметка после встречи",
        page,
        screenshot_name="note-page",
        focus=None,
        label_en="Note after meeting",
        details=(
            "Заметка записана обычным текстом — без форм и карточек. "
            "Рядом с резюме — круглая кнопка обновления: она запускает "
            "AI-разбор текста."
        ),
        details_en=(
            "The note is written in plain text — no forms or cards. "
            "Next to the summary sits a round refresh button: it "
            "starts the AI analysis of the text."
        ),
    )

    refresh = note_page.locator(".summary-card .round-btn")
    await expect(refresh).to_be_visible(timeout=30_000)
    await refresh.click()
    analysis_modal = page.locator("networkle-ai-analysis-modal")
    await expect(analysis_modal).to_be_visible(timeout=120_000)
    await expect(analysis_modal.get_by_text(contact_name, exact=False).first).to_be_visible(
        timeout=60_000
    )
    await scenario.step(
        "AI нашёл записи и связи",
        page,
        screenshot_name="ai-analysis-modal",
        focus=None,
        label_en="AI found records and links",
        details=(
            "AI-разбор показывает, что он понял из текста: резюме "
            "заметки, предложенные записи (контакт, компания) и связи "
            "между ними. Каждую строку можно поправить прямо здесь, "
            "прежде чем записи попадут в картотеку."
        ),
        details_en=(
            "AI analysis shows what it understood from the text: a "
            "note summary, suggested records (contact, company) and "
            "links between them. Each row can be edited right here "
            "before the records reach the card index."
        ),
    )

    apply_btn = analysis_modal.get_by_role("button", name=re.compile("Применить|Apply"))
    await expect(apply_btn).to_be_visible(timeout=30_000)
    await apply_btn.click()
    await expect(
        analysis_modal.get_by_text(re.compile("применён|applied", re.I), exact=False).first
    ).to_be_visible(timeout=60_000)

    _ = await page.goto(f"{networkle_ui.origin}/networkle/entities", wait_until="domcontentloaded")
    entities_page = page.locator("networkle-entities-page")
    await expect(entities_page).to_be_visible(timeout=60_000)
    await expect(entities_page.get_by_text(contact_name, exact=False).first).to_be_visible(
        timeout=60_000
    )
    await scenario.step(
        "Проверьте найденные данные",
        page,
        focus=None,
        screenshot_name="checkpoint-2",
        label_en="Review the detected data",
        details="Сверьте имя контакта, компанию и предложенные связи с текстом заметки. После проверки можно безопасно применить разбор.",
        details_en="Compare the contact, company and suggested links with the note text. After review, the analysis can be applied safely.",
    )
    await scenario.step(
        "Записи в картотеке",
        page,
        screenshot_name="ai-created-entity",
        focus=None,
        label_en="Records in the card index",
        details=(
            "**Демонстрация результата.** Сверьте имена и связи в картотеке с исходной заметкой о "
            "встрече.\n\n"
            "**Итог.** Подтверждённые данные доступны в карточках клиентов."
        ),
        details_en=(
            "**Result demonstration.** Compare the names and links with the original meeting note.\n\n"
            "**Summary.** The approved details are now in the customer records."
        ),
    )
