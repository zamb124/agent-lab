"""Документационный сценарий: мозг памяти в чате агента.

Пользователь общается с агентом, у которого два банка памяти. В шапке чата —
слившиеся мозги банков; в ленте видно, как агент вспоминает записи; клик по
баджу раскрывает, что именно нашлось; клик по мозгу открывает живой граф
использованной памяти сессии.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.crm_activity_tasks_helpers import CRM_API_PREFIX, crm_api_origin
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_llm_payload,
    flows_open_chat_page,
)
from tests.ui.e2e_worker import ui_e2e_scope_headers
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
    # Runtime-граница памяти ноды — один namespace (два разных банка на ноде —
    # ошибка resolution). Банк агента на ноде; банк клиента — flow-level,
    # чтобы мозгов в шапке было два, а исполнение честно работало с одним.
    payload["nodes"]["agent"]["resources"] = {
        "mem_agent": {"resource_type": "agent_memory", "config": {"namespace": bank_a}},
    }
    payload["resources"] = {
        "mem_client": {
            "resource_type": "agent_memory",
            "config": {"namespace": bank_b, "show_in_chat": True, "capture_enabled": False},
        },
    }
    return payload


async def _ensure_namespace(
    origin: str, auth_token: str, *, namespace: str, description: str
) -> None:
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/namespaces",
            json={"name": namespace, "description": description, "template_id": "agent_memory"},
        )
    if response.status_code not in (200, 201, 409):
        raise AssertionError(f"POST namespaces failed: {response.status_code} {response.text}")


async def _seed_memory_entry(
    origin: str,
    auth_token: str,
    *,
    namespace: str,
    name: str,
    description: str,
    question: str | None = None,
) -> None:
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/entities",
            json={
                "entity_type": "mental_model" if question is not None else "fact",
                "namespace": namespace,
                "name": name,
                "description": description,
                "attributes": (
                    {"question": question, "answer": description}
                    if question is not None
                    else {"kind": "world"}
                ),
            },
        )
    if response.status_code != 200:
        raise AssertionError(f"POST entities failed: {response.status_code} {response.text}")


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="chat-memory-brain",
    title="Мозг памяти в чате агента",
    title_en="Memory brain in the agent chat",
    description=(
        "**Для чего:** видеть, что агент помнит и чем пользуется прямо во время "
        "разговора.\n\n"
        "**Какие проблемы решает:** можно проверить, какие записи агент использовал в ответе.\n\n"
        "**Результат:** в шапке чата живут мозги банков памяти — они пульсируют, "
        "когда агент обращается к памяти. В ленте видно каждое обращение, а по "
        "клику на мозг открывается живой граф использованной памяти."
    ),
    description_en=(
        "**Purpose:** see what the agent remembers and uses right during the "
        "conversation.\n\n"
        "**Problems solved:** check which records the agent used in its answer.\n\n"
        "**Result:** memory bank brains live in the chat header — they pulse "
        "when the agent recalls. Every recall is visible in the feed, and "
        "clicking a brain opens a live graph of the memory used in the session."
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
    await _ensure_namespace(
        crm_ui.origin, auth_token_system, namespace=bank_a, description="Память агента."
    )
    await _ensure_namespace(
        crm_ui.origin, auth_token_system, namespace=bank_b, description="Память клиента."
    )
    # CRM groups mental models before facts. The chip previews three entries,
    # so seed the rule as a question and answer in the first group.
    question = "Регламент отчётности пятницы"
    await _seed_memory_entry(
        crm_ui.origin,
        auth_token_system,
        namespace=bank_a,
        name=question,
        question=question,
        description="Каждую пятницу агент напоминает про регламент отчётности: сводка до полудня.",
    )
    await _seed_memory_entry(
        crm_ui.origin,
        auth_token_system,
        namespace=bank_a,
        name="Поставщик зелени Луч",
        description="Поставщик Луч привозит зелень по вторникам, оплата постфактум.",
    )
    await _seed_memory_entry(
        crm_ui.origin,
        auth_token_system,
        namespace=bank_b,
        name="Клиент Иван предпочитает звонки",
        description="Иван просит звонить вместо переписки по важным вопросам.",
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

    # Мозги видны до первого сообщения — из memory_banks интерфейса.
    brains = page.locator("flows-chat-page platform-flow-ui flow-ui-memory-brains")
    await expect(brains).to_be_visible(timeout=30_000)
    brain_buttons = brains.locator("button.brain-btn")
    await expect(brain_buttons).to_have_count(2, timeout=15_000)

    await scenario.step(
        "Мозги памяти в шапке чата",
        page,
        screenshot_name="chat-brains-in-topbar",
        focus=brains,
        label_en="Memory brains in the chat header",
        details=(
            "В правом верхнем углу чата — мозги банков памяти агента. У этого "
            "агента их два, и они сливаются в живую стопку. Мозг виден сразу: "
            "вы знаете, что агент помнит, ещё до первого сообщения."
        ),
        details_en=(
            "In the top right of the chat are the agent's memory bank brains. "
            "This agent has two, merging into a living stack. The brain is "
            "visible immediately: you know the agent remembers before the "
            "first message."
        ),
    )

    await flows_chat_send_message(page, question)
    memory_chip = page.locator(
        "flows-chat-page platform-flow-ui .fu-chip[data-kind='memory']"
    ).first
    await expect(memory_chip).to_be_visible(timeout=120_000)

    await scenario.step(
        "В ленте видно: агент вспомнил память",
        page,
        screenshot_name="chat-memory-chip-in-feed",
        focus=memory_chip,
        label_en="Memory recall visible in the feed",
        details=(
            "Найдите в диалоге отметку «Вспомнил N из памяти». Число показывает, "
            "сколько записей нашёл агент. Чтобы проверить ответ, откройте отметку "
            "и сверьте найденные записи с вашим вопросом."
        ),
        details_en=(
            "Find the ‘Recalled N from memory’ label in the conversation. The number "
            "shows how many entries the agent retrieved. Open it to compare the entries "
            "with your question."
        ),
    )

    # Клик по баджу — раскрывается карточка с результатами recall.
    await memory_chip.locator("summary").click()
    detail = page.locator("flows-chat-page platform-flow-ui .memory-detail").first
    await expect(detail).to_be_visible(timeout=5_000)
    await expect(detail).to_contain_text(question, timeout=5_000)

    await scenario.step(
        "Проверьте найденные записи",
        page,
        screenshot_name="chat-memory-chip-detail",
        focus=detail,
        label_en="Check the retrieved entries",
        details=(
            "В карточке видны первые три результата или меньше. Найдите запись "
            "«Регламент отчётности пятницы». Проверьте её название, тип и способы поиска."
        ),
        details_en=(
            "The preview shows up to three results. Look for the Friday reporting rule "
            "and check its title, type and retrieval methods."
        ),
    )
    # закрываем карточку, чтобы не перекрывала топбар
    await memory_chip.locator("summary").click()

    # Клик по мозгу первого банка — панель с живым графом использованной памяти.
    await brain_buttons.first.click()
    panel = page.locator("flows-chat-page platform-flow-ui flow-ui-memory-brains .panel")
    await expect(panel).to_be_visible(timeout=5_000)
    await expect(panel).to_contain_text(question, timeout=8_000)

    await scenario.step(
        "Живой граф памяти по клику на мозг",
        page,
        screenshot_name="chat-memory-brain-panel",
        focus=panel,
        label_en="Live memory graph on brain click",
        details=(
            "**Демонстрация результата.** Нажмите на значок памяти. На графе видна запись о пятничной отчётности.\n\n"
            "**Итог.** По графу и ленте под ним можно проверить, что агент вспомнил в этом разговоре."
        ),
        details_en=(
            "**Result demonstration.** Click the memory icon. The graph includes the Friday reporting record.\n\n"
            "**Summary.** Use the graph and the feed below it to review what the agent recalled during this chat."
        ),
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
