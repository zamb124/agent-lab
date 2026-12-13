"""Документационный сценарий: мозг памяти в embed-виджете агента на сайте.

Виджет самодостаточен: мозги банков, чипы recall/retain и панель графа живут
внутри embed без CRM UI — всё приезжает по A2A-стриму из memory_banks.
"""

from __future__ import annotations

import re

import httpx2
import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.crm_activity_tasks_helpers import CRM_API_PREFIX, crm_api_origin
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_llm_payload,
)
from tests.ui.e2e.test_embed_autoload_browser import (
    _attach_embed_page_diagnostics,
    _build_embed_page_html,
    _create_embed_config,
    _delete_embed_config,
    _external_embed_origin,
    _flows_api_origin,
    _frontend_api_origin,
    _wait_flow_ui_embed,
)
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_scope_headers
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


async def _crm_post(origin: str, token: str, path: str, json: dict[str, object]) -> None:
    # Системная компания харнесса (ui-gw0) — инициализирована канонично, шаблоны
    # на месте; scope-заголовки харнесса — тот же путь, что chat-сценарий памяти.
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(f"{CRM_API_PREFIX}{path}", json=json)
    if response.status_code not in (200, 201, 409):
        raise AssertionError(f"POST {path} failed: {response.status_code} {response.text}")


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="embed-memory-brain",
    title="Мозг памяти в embed-виджете агента",
    title_en="Memory brain in the embed widget",
    description=(
        "**Для чего:** агент на сайте клиента помнит заказчика и показывает это "
        "прямо в виджете.\n\n"
        "**Какие проблемы решает:** можно узнать, на какие сведения опирается ответ.\n\n"
        "**Результат:** в шапке виджета живут мозги банков памяти, в ленте видно "
        "обращения к памяти, клик по мозгу открывает граф использованной памяти — "
        "всё внутри виджета, без перехода в платформу."
    ),
    description_en=(
        "**Purpose:** the agent embedded on a customer site remembers the client "
        "and shows it right in the widget.\n\n"
        "**Problems solved:** see which records informed the answer.\n\n"
        "**Result:** memory bank brains live in the widget header, recalls are "
        "visible in the feed, and clicking a brain opens the session memory "
        "graph — all inside the widget."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300, func_only=True)
async def test_embed_memory_brain(
    embed_browser_http_stack_ready,
    taskiq_worker,
    frontend_ui: AppUI,
    flows_ui: AppUI,
    auth_token_system: str,
    crm_ui: AppUI,
    unique_id: str,
    page: Page,
    scenario: ScenarioRecorder,
) -> None:
    _ = embed_browser_http_stack_ready, taskiq_worker
    auth_headers = {"Authorization": f"Bearer {auth_token_system}"}
    page.set_default_timeout(20_000)

    frontend_origin = _frontend_api_origin(frontend_ui).rstrip("/")
    flows_public_base = _flows_api_origin(flows_ui).rstrip("/")

    bank_a = f"embed_mem_a_{unique_id}"
    bank_b = f"embed_mem_b_{unique_id}"

    # Два банка памяти через каноничный CRM REST системным токеном: capture-enabled
    # на ноде (retain) и flow-level со show_in_chat — recall один логический.
    token = auth_token_system
    await _crm_post(crm_ui.origin, token, "/namespaces", {"name": bank_a, "description": "Память агента.", "template_id": "agent_memory"})
    await _crm_post(crm_ui.origin, token, "/namespaces", {"name": bank_b, "description": "Память клиента.", "template_id": "agent_memory"})
    await _crm_post(crm_ui.origin, token, "/entities", {
        "entity_type": "fact", "namespace": bank_a,
        "name": "Поставщик зелени Луч",
        "description": "Поставщик Луч привозит зелень по вторникам, оплата постфактум.",
        "attributes": {"kind": "world"},
    })
    await _crm_post(crm_ui.origin, token, "/entities", {
        "entity_type": "fact", "namespace": bank_b,
        "name": "Клиент Иван предпочитает звонки",
        "description": "Иван просит звонить вместо переписки по важным вопросам.",
        "attributes": {"kind": "world"},
    })

    flow_id = flows_doc_flow_id("embed_memory", unique_id)
    payload = flows_llm_payload(flow_id, name="Embed Memory Agent", prompt="Отвечай кратко и по делу.")
    payload["nodes"]["agent"]["resources"] = {
        "mem_agent": {"resource_type": "agent_memory", "config": {"namespace": bank_a}},
    }
    payload["resources"] = {
        "mem_client": {
            "resource_type": "agent_memory",
            "config": {"namespace": bank_b, "show_in_chat": True, "capture_enabled": False},
        },
    }
    await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)
    company_id = ui_e2e_company_id()

    script_src = f"{frontend_origin}/static/core/lib/embed-flow-ui/flow-ui-embed-autoload.js"
    flows_base = f"{flows_public_base}/flows"
    errors, network_events, _static_urls, _a2a_bodies = await _attach_embed_page_diagnostics(page)

    embed_id = await _create_embed_config(
        frontend_origin,
        auth_headers,
        flow_id=flow_id,
        unique_id=unique_id,
        show_launcher=True,
    )
    async with httpx2.AsyncClient(base_url=frontend_origin, follow_redirects=True, timeout=30.0) as fc:
        mint = await fc.post(
            f"/frontend/api/embed/configs/{embed_id}/session-token",
            headers=auth_headers,
            json={"expires_in_seconds": 300},
        )
        assert mint.status_code == 200, mint.text
        token_payload_for_host = {"token": mint.json()["token"]}

    page_html = _build_embed_page_html(
        script_src=script_src,
        embed_id=embed_id,
        flows_base=flows_base,
        frontend_origin=frontend_origin,
        company_id=company_id,
        show_launcher=True,
        locale="ru",
        initial_open=True,
    )
    user_line = "что ты помнишь про поставщика Луч"

    try:
        with _external_embed_origin(html_page_utf8=page_html, token_payload=token_payload_for_host) as host_origin:
            await page.goto(f"{host_origin}/", wait_until="domcontentloaded", timeout=10_000)
            await _wait_flow_ui_embed(page, errors, network_events)

            root = page.locator("flow-ui-drawer platform-flow-ui, platform-flow-ui").first
            # Мозги банков в шапке виджета — до первого сообщения
            brains = root.locator("flow-ui-memory-brains")
            await expect(brains).to_be_visible(timeout=15_000)
            await scenario.step(
                "Мозги памяти в шапке embed-виджета",
                page,
                screenshot_name="embed-brains-in-header",
                focus=brains,
                label_en="Memory brains in the embed widget header",
                details=(
                    "Виджет на сайте клиента: в шапке чата — мозги банков памяти. "
                    "Виджет самодостаточен: вся память приезжает по A2A-стриму."
                ),
                details_en=(
                    "Widget on a customer site: memory bank brains in the chat "
                    "header. The widget is self-sufficient: memory arrives over "
                    "the A2A stream."
                ),
            )

            textarea = root.locator('textarea[data-canon="composer"]').first
            await expect(textarea).to_be_visible(timeout=8_000)
            await textarea.fill(user_line)
            send_btn = root.get_by_role("button", name=re.compile(r"^(Send|Отправить)$")).first
            await expect(send_btn).to_be_enabled(timeout=5_000)
            await send_btn.click()

            # Чип recall в ленте виджета — один логический, не веер
            recall_chip = root.locator(".fu-chip[data-kind='memory']").first
            await expect(recall_chip).to_be_visible(timeout=90_000)
            await scenario.step(
                "Чип памяти в ленте embed-виджета",
                page,
                screenshot_name="embed-memory-chip-in-feed",
                focus=recall_chip,
                label_en="Memory chip in the embed widget feed",
                details="Нажмите на отметку памяти в сообщении, чтобы увидеть найденные записи.",
                details_en="Select the memory chip in the message to see the records the agent found.",
            )

            # detail-карточка чипа — что именно вспомнил агент
            await recall_chip.locator("summary").click()
            detail = root.locator(".memory-detail").first
            await expect(detail).to_be_visible(timeout=5_000)
            await expect(detail).to_contain_text("Поставщик зелени Луч", timeout=5_000)
            await scenario.step(
                "Проверьте источник ответа",
                page,
                focus=detail,
                screenshot_name="embed-memory-detail",
                label_en="Check the source of the answer",
                details="В этом примере агент нашёл запись о поставщике «Луч». Сверьте её с ответом и сверните список.",
                details_en="Here the agent found a record about the supplier Luch. Compare it with the answer and collapse the list.",
            )
            await recall_chip.locator("summary").click()

            # Клик по мозгу — панель графа внутри виджета
            await brains.locator("button.brain-btn").first.click()
            panel = root.locator("flow-ui-memory-brains .panel").first
            await expect(panel).to_be_visible(timeout=8_000)
            await expect(panel).to_contain_text("Поставщик зелени Луч", timeout=8_000)
            await scenario.step(
                "Граф памяти внутри embed-виджета",
                page,
                screenshot_name="embed-memory-brain-panel",
                focus=panel,
                label_en="Memory graph inside the embed widget",
                details=(
                    "**Демонстрация результата.** Нажмите на значок памяти в шапке. На графе видна запись о поставщике.\n\n"
                    "**Итог.** Источники ответа доступны прямо в виджете на сайте."
                ),
                details_en=(
                    "**Result demonstration.** Click the memory icon in the header. The graph includes the supplier record.\n\n"
                    "**Summary.** You can inspect the sources of an answer within the website widget."
                ),
            )
    finally:
        await _delete_embed_config(frontend_origin, auth_headers, embed_id)
