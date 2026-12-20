"""Проверка ответа о поставках в анонимном виджете сайта."""

from __future__ import annotations

import re

import httpx2
import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.crm_activity_tasks_helpers import crm_api_create_entity, crm_api_ensure_namespace
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_llm_payload,
    flows_reveal_activity,
    flows_seed_mock_llm,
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


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="embed-memory-brain",
    title="Как проверить ответ агента в виджете на сайте",
    title_en="Check an agent’s reply in a website widget",
    description=(
        "**Для чего:** Проверьте, какие сведения из диалога доступны агенту во встроенном чате.\n\n"
        "**Какие проблемы решает:** Если агент обращается к нескольким банкам, один из них может "
        "ничего не найти. Как понять, откуда взялся ответ?\n\n"
        "**Результат:** Вы откроете запись о поставщике и увидите историю поиска в этом разговоре."
    ),
    description_en=(
        "**Purpose:** Check what the agent remembers in an embedded chat.\n\n"
        "**Problems solved:** An agent may search several banks and find a match in just one of them. "
        "Which record supports the reply?\n\n"
        "**Result:** You will inspect the supplier record and the search history for the "
        "conversation."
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
    await page.set_viewport_size({"width": 620, "height": 900})
    await page.set_extra_http_headers(ui_e2e_scope_headers())

    frontend_origin = _frontend_api_origin(frontend_ui).rstrip("/")
    flows_public_base = _flows_api_origin(flows_ui).rstrip("/")

    bank_a = f"embed_mem_a_{unique_id}"
    bank_b = f"embed_mem_b_{unique_id}"

    for bank in (bank_a, bank_b):
        await crm_api_ensure_namespace(
            crm_ui.origin, auth_token_system, namespace=bank, template_id="agent_memory"
        )
    await crm_api_create_entity(
        crm_ui.origin, auth_token_system, namespace=bank_a, entity_type="fact",
        name="Поставщик зелени Луч",
        description="Поставщик Луч привозит зелень по вторникам, оплата постфактум.",
        attributes={"kind": "world"},
    )
    await crm_api_create_entity(
        crm_ui.origin, auth_token_system, namespace=bank_b, entity_type="fact",
        name="Клиент Иван предпочитает звонки",
        description="Иван просит звонить вместо переписки по важным вопросам.",
        attributes={"kind": "world"},
    )

    flow_id = flows_doc_flow_id("embed_memory", unique_id)
    payload = flows_llm_payload(flow_id, name="Закупки", prompt="Отвечай кратко и по делу.")
    payload["nodes"]["agent"]["resources"] = {
        "mem_agent": {"resource_type": "agent_memory", "name": "Поставщики", "config": {"namespace": bank_a, "capture_enabled": False}},
    }
    payload["resources"] = {
        "mem_client": {
            "resource_type": "agent_memory",
            "name": "Клиенты",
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
        assistant_title="Закупки",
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
    user_line = "Когда поставщик «Луч» привозит зелень?"

    try:
        with _external_embed_origin(html_page_utf8=page_html, token_payload=token_payload_for_host) as host_origin:
            await page.goto(f"{host_origin}/", wait_until="domcontentloaded", timeout=10_000)
            await _wait_flow_ui_embed(page, errors, network_events)

            root = page.locator("flow-ui-drawer platform-flow-ui, platform-flow-ui").first
            # Мозги банков в шапке виджета — до первого сообщения
            brains = root.locator("flow-ui-memory-brains")
            await expect(brains).to_be_visible(timeout=15_000)
            await scenario.step(
                "Откройте чат на сайте",
                page,
                screenshot_name="embed-brains-in-header",
                focus=brains,
                label_en="Open the website chat",
                details="Нажмите круглую кнопку чата внизу страницы. В шапке окна найдите значки памяти. В этом примере подключены банки «Поставщики» и «Клиенты».",
                details_en="Select the round chat button at the bottom of the site. Look for the memory icons in the header. This example uses the Suppliers and Clients banks.",
            )

            textarea = root.locator('textarea[data-canon="composer"]').first
            await expect(textarea).to_be_visible(timeout=8_000)
            answer = "Поставщик «Луч» привозит зелень по вторникам. Оплата после доставки."
            await flows_seed_mock_llm([answer] * 4)
            await textarea.fill(user_line)
            send_btn = root.get_by_role("button", name=re.compile(r"^(Send|Отправить)$")).first
            await expect(send_btn).to_be_enabled(timeout=5_000)
            await send_btn.click()

            # Чип recall в ленте виджета — один логический, не веер
            recall_chip = root.locator(".fu-chip[data-kind='memory']").filter(has_text="Вспомнил 1").first
            await flows_reveal_activity(recall_chip, timeout=90_000)
            await expect(root.get_by_text(answer, exact=False).first).to_be_visible(timeout=20_000)
            await scenario.step(
                "Найдите отметку с результатом",
                page,
                screenshot_name="embed-memory-chip-in-feed",
                focus=recall_chip,
                label_en="Find the search that returned a match",
                details="Спросите, когда «Луч» привозит зелень. Раскройте «Действия» над ответом. Появятся две отметки. Одна сообщает, что записей нет. Нажмите «Вспомнил 1 из памяти», чтобы увидеть найденную запись.",
                details_en="Ask when Luch delivers fresh herbs. Expand Activity above the reply to see both labels. One bank returned no matches. Select ‘Recalled 1 from memory’ to see the matching record.",
            )

            # detail-карточка чипа — что именно вспомнил агент
            await recall_chip.locator("summary").click()
            detail = recall_chip.locator(".memory-detail")
            await expect(detail).to_be_visible(timeout=5_000)
            await expect(detail).to_contain_text("Поставщик зелени Луч", timeout=5_000)
            await scenario.step(
                "Проверьте название записи",
                page,
                screenshot_name="embed-memory-detail",
                focus=detail,
                label_en="Check the record title",
                details="В списке виден «Поставщик зелени Луч». Сверьте название с вашим вопросом. Если агент нашёл другого поставщика, уточните запрос. Нажмите на отметку снова, чтобы свернуть список.",
                details_en="The record identifies Luch as the supplier of fresh herbs. Compare the name with your question. If the supplier differs, refine your query. Select the label again to collapse the list.",
            )
            await recall_chip.locator("summary").click()

            # Клик по мозгу — панель графа внутри виджета
            await brains.get_by_role("button", name="Поставщики").click()
            panel = root.locator("flow-ui-memory-brains .panel").first
            await expect(panel).to_be_visible(timeout=8_000)
            await expect(panel).to_contain_text("Поставщик зелени Луч", timeout=8_000)
            await scenario.step(
                "Посмотрите историю поиска",
                page,
                screenshot_name="embed-memory-brain-panel",
                focus=panel,
                label_en="Review the search history",
                details="**Демонстрация результата.** Нажмите значок «Поставщики» в шапке виджета. На графе видна запись о компании «Луч». Под ним можно проверить, сколько записей нашёл агент.\n\n**Итог.** Вы нашли источник ответа прямо в чате на сайте.",
                details_en="**Result demonstration.** Select Suppliers in the widget header. The graph shows the Luch record. The log below tells you how many matches the agent found.\n\n**Summary.** You traced the reply to its source within the website chat.",
            )
    finally:
        await _delete_embed_config(frontend_origin, auth_headers, embed_id)
