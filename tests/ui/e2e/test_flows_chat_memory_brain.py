"""Проверка ответа в чате по записи из банка отчётности."""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.crm_activity_tasks_helpers import crm_api_create_entity, crm_api_ensure_namespace
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_llm_payload,
    flows_open_chat_page,
    flows_reveal_activity,
    flows_seed_mock_llm,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.fixture
def flows_chat_browser_stack_ready(flows_service, taskiq_worker):
    """HTTP flows + TaskIQ worker перед browser-сценарием чата с памятью."""
    _ = flows_service, taskiq_worker
    yield


def _memory_payload(flow_id: str, bank_a: str, bank_b: str) -> dict:
    payload = flows_llm_payload(
        flow_id, name="Помощник с памятью", prompt="Отвечай кратко и по делу."
    )
    payload["nodes"]["agent"]["resources"] = {
        "mem_agent": {"resource_type": "agent_memory", "name": "Отчётность", "config": {"namespace": bank_a, "capture_enabled": False}},
    }
    payload["resources"] = {
        "mem_client": {
            "resource_type": "agent_memory",
            "name": "Клиенты",
            "config": {"namespace": bank_b, "show_in_chat": True, "capture_enabled": False},
        },
    }
    return payload


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="chat-memory-brain",
    title="Как проверить, что агент нашёл в памяти",
    title_en="Check what the agent found in memory",
    description=(
        "**Для чего:** Посмотрите, какие сведения о собеседнике агент использует в чате.\n\n"
        "**Какие проблемы решает:** Когда подключено несколько банков, по ответу трудно понять, где "
        "агент искал сведения.\n\n"
        "**Результат:** Вы найдёте запись рядом с ответом и откроете историю обращений к нужному "
        "банку."
    ),
    description_en=(
        "**Purpose:** See what the agent remembers about the person in the chat.\n\n"
        "**Problems solved:** A reply alone may leave you wondering which of several connected banks "
        "the agent searched.\n\n"
        "**Result:** You will find the matching record in the chat and see when the agent consulted "
        "that bank."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300, func_only=True)
async def test_flows_chat_memory_brain(
    flows_chat_browser_stack_ready,
    flows_ui: AppUI,
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    _ = flows_chat_browser_stack_ready
    page = ui_page_system
    page.set_default_timeout(45_000)
    console_msgs: list[str] = []
    page.on(
        "console",
        lambda msg: (
            console_msgs.append(
                f"{msg.type}: {msg.text[:300]} at {urlsplit(msg.location['url']).path}"
            )
            if msg.type == "error"
            else None
        ),
    )
    page.on("pageerror", lambda err: console_msgs.append(f"pageerror: {str(err)[:300]}"))

    flow_id = flows_doc_flow_id("chat_memory", unique_id)
    bank_a = f"bb_chat_a_{unique_id}"
    bank_b = f"bb_chat_b_{unique_id}"
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        _memory_payload(flow_id, bank_a, bank_b),
    )
    await crm_api_ensure_namespace(
        crm_ui.origin, auth_token_system, namespace=bank_a, template_id="agent_memory"
    )
    await crm_api_ensure_namespace(
        crm_ui.origin, auth_token_system, namespace=bank_b, template_id="agent_memory"
    )
    # CRM groups mental models before facts. The chip previews three entries,
    # so seed the rule as a question and answer in the first group.
    question = "Когда сдавать пятничную сводку?"
    deadline = "Каждую пятницу агент напоминает про регламент отчётности: сводка до полудня."
    await crm_api_create_entity(
        crm_ui.origin, auth_token_system, namespace=bank_a, entity_type="mental_model",
        name=question, description=deadline, attributes={"question": question, "answer": deadline},
    )
    await crm_api_create_entity(
        crm_ui.origin, auth_token_system, namespace=bank_b, entity_type="fact",
        name="Клиент Иван предпочитает звонки",
        description="Иван просит звонить вместо переписки по важным вопросам.",
        attributes={"kind": "world"},
    )

    # Русская локаль каноничным путём платформы: cookie language=ru — именно его
    # выставляет i18n-effect реальному пользователю. Без него голый headless-браузер
    # резолвит navigator en-US, и chrome flow-ui рендерится по-английски.
    await page.context.add_cookies(
        [
            {"name": "language", "value": "ru", "url": flows_ui.origin},
        ]
    )
    # localStorage — каноничный сигнал платформенной локали, который auto-резолв
    # flow-ui читает детерминированно с самого первого рендера, без гонки тайминга
    # i18n-эффекта (chrome на русском грузится серверным профилем пользователя,
    # а html lang появляется поздно — cookie в document.cookie JS не видит).
    await page.context.add_init_script("localStorage.setItem('platform:core:locale', 'ru');")
    await flows_open_chat_page(page, flows_ui, flow_id)
    await flows_chat_wait_ready(page)
    await page.set_viewport_size(_DESKTOP)

    brains = page.locator("flows-chat-page platform-flow-ui flow-ui-memory-brains")
    await expect(brains).to_be_visible(timeout=30_000)
    brain_buttons = brains.locator("button.brain-btn")
    await expect(brain_buttons).to_have_count(2, timeout=15_000)

    await scenario.step(
        "Найдите банки в шапке чата",
        page,
        screenshot_name="chat-brains-in-topbar",
        focus=brains,
        label_en="Find the banks in the chat header",
        details="Откройте новый диалог. Справа вверху видны два значка памяти. Наведите указатель на каждый, чтобы прочитать названия. Здесь подключены «Клиенты» и «Отчётность».",
        details_en="Start a conversation. Two memory icons appear at the top right. Hover over each to see its name. This agent uses the Clients and Reporting banks.",
    )

    answer = "Пятничную сводку нужно отправить до полудня."
    await flows_seed_mock_llm([answer] * 4)
    await flows_chat_send_message(page, question)
    memory_chip = page.locator(
        "flows-chat-page platform-flow-ui .fu-chip[data-kind='memory']"
    ).filter(has_text="Вспомнил 1").first
    await flows_reveal_activity(memory_chip, timeout=120_000)
    await expect(page.get_by_text(answer, exact=False).first).to_be_visible(timeout=20_000)

    await scenario.step(
        "Спросите о пятничной сводке",
        page,
        screenshot_name="chat-memory-chip-in-feed",
        focus=memory_chip,
        label_en="Ask about the Friday report",
        details="Введите «Когда сдавать пятничную сводку?» Раскройте «Действия» над ответом и найдите отметку «Вспомнил 1 из памяти». У каждого банка своя отметка. Если агент ничего не нашёл, попробуйте слова из заголовка записи.",
        details_en="Type ‘When is the Friday report due?’ Expand Activity above the reply and look for ‘Recalled 1 from memory’. Each bank has its own label. If the search turns up nothing, try words from the record title.",
    )

    # Клик по баджу — раскрывается карточка с результатами recall.
    await memory_chip.locator("summary").click()
    detail = memory_chip.locator(".memory-detail")
    await expect(detail).to_be_visible(timeout=5_000)
    await expect(detail).to_contain_text(question, timeout=5_000)

    await scenario.step(
        "Раскройте найденную запись",
        page,
        screenshot_name="chat-memory-chip-detail",
        focus=detail,
        label_en="Inspect the record",
        details="Нажмите «Вспомнил 1 из памяти». В карточке сверьте название «Когда сдавать пятничную сводку?» и имя банка «Отчётность». Здесь видно, что нашёл поиск. Если срок важен, откройте исходную запись и проверьте дату.",
        details_en="Select ‘Recalled 1 from memory’. Check the record title and the bank name, Reporting. This shows what the search retrieved. If the deadline matters, open the original record to confirm it.",
    )
    # закрываем карточку, чтобы не перекрывала топбар
    await memory_chip.locator("summary").click()

    await brains.get_by_role("button", name="Отчётность").click()
    panel = page.locator("flows-chat-page platform-flow-ui flow-ui-memory-brains .panel")
    await expect(panel).to_be_visible(timeout=5_000)
    await expect(panel).to_contain_text(question, timeout=8_000)

    await scenario.step(
        "Откройте историю банка «Отчётность»",
        page,
        screenshot_name="chat-memory-brain-panel",
        focus=panel,
        label_en="Review activity in Reporting",
        details="**Демонстрация результата.** Сверните список и нажмите значок «Отчётность» в шапке. На графе видна запись о пятничной сводке. Под графом перечислены обращения к этому банку.\n\n**Итог.** Вы проверили, в каком банке нашлась запись о сроке сдачи отчёта.",
        details_en="**Result demonstration.** Collapse the list and select Reporting in the header. Find the Friday report on the graph and the activity log below it.\n\n**Summary.** You can identify the bank and record that matched the question about the deadline.",
    )

    errors = [m for m in console_msgs if m.startswith(("error", "pageerror"))]
    # Environmental-шум многоorigin'ового тестового стека: страница чата живёт на
    # origin flows-сервиса, а /sw.js обслуживает только frontend-сервис (в проде один
    # домен, не воспроизводится). Браузерное сообщение SW не подавляется из JS.
    errors = [
        m
        for m in errors
        if "bad HTTP response code (404)" not in m and "Failed to register a ServiceWorker" not in m
    ]
    assert not errors, f"console errors: {errors[:4]}"
