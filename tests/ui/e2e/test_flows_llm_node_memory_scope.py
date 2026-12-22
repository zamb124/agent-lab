"""Приёмочная спека memory-секции LLM node-редактора (scopes.mdc).

Проверяет на живом стеке в Chromium интеграционный путь скоупов памяти:
1. Memory-секция ноды рендерится в состоянии empty и аттачит память кликом —
   без ручного редактирования JSON ветки.
2. Attached-карточка показывает namespace банка — placement-скоуп виден пользователю.
3. Аттаченный memory-ресурс несёт scope-семантику capture_scope в конфиге ветки
   (default agent по канону) — node-editor путь пишет честный scope enum.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_llm_payload,
    flows_open_editor,
    flows_open_node_editor,
)
from tests.ui.harness import AppUI

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.mark.usefixtures("labor_law_revision")
@pytest.mark.no_test_doubles
@pytest.mark.asyncio
@pytest.mark.timeout(180, func_only=True)
async def test_llm_node_memory_section_attach_writes_scope_semantics(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("node_mem_scope", unique_id)
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(flow_id, name="Нода памяти", prompt="Отвечай кратко."),
    )
    await flows_open_editor(page, flows_ui, flow_id, layout="canvas")
    await page.set_viewport_size(_DESKTOP)
    await flows_open_node_editor(page, "agent")

    editor = page.locator("flows-llm-node-editor:visible").last
    await expect(editor).to_be_visible(timeout=30_000)

    # 1. Memory-секция стартует в empty, аттач — один клик.
    memory_block = editor.locator("section.memory-block").first
    await expect(memory_block).to_be_visible(timeout=15_000)
    await expect(memory_block).to_have_attribute("data-memory-state", "empty", timeout=10_000)

    attach_btn = memory_block.locator("[data-memory-attach]").first
    await expect(attach_btn).to_be_visible(timeout=10_000)
    await attach_btn.click()
    await expect(memory_block).to_have_attribute("data-memory-state", "attached", timeout=45_000)

    # 2. Attached-карточка показывает namespace — placement-скоуп виден пользователю.
    card = memory_block.locator(".memory-card").first
    await expect(card).to_be_visible(timeout=10_000)

    # 3. Scope-семантика в конфиге ветки: memory-ресурс несёт capture_scope enum.
    scope_info = await page.locator("flows-flow-canvas").first.evaluate(
        """
        (el) => {
            const data = el._branchData();
            const nodes = data.nodes || {};
            const agent = nodes['agent'] || {};
            const resources = { ...(data.resources || {}), ...(agent.resources || {}) };
            for (const [key, res] of Object.entries(resources)) {
                if (res && typeof res === 'object') {
                    const type = res.resource_type || res.type || '';
                    if (type.includes('memory')) {
                        const config = res.config || {};
                        return {
                            key,
                            type,
                            capture_scope: config.capture_scope ?? null,
                            namespace: config.namespace ?? null,
                        };
                    }
                }
            }
            return null;
        }
        """
    )
    assert scope_info is not None, "memory-ресурс не появился в конфиге ветки после attach"
    assert scope_info["capture_scope"] in (None, "agent"), (
        f"default capture_scope обязан быть agent (или отсутствовать = agent), "
        f"получено {scope_info['capture_scope']!r}"
    )
    assert scope_info["type"].startswith("agent_memory"), (
        f"аттач создал ресурс не memory-типа: {scope_info['type']!r}"
    )

    # Каталог в той же секции. Новое подключение не меняет локальный адрес записи.
    await memory_block.locator("[data-memory-catalog]").click()
    catalog = memory_block.locator("networkle-memory-catalog")
    publication = catalog.locator('[data-address="publication:ru-law"]')
    await expect(publication).to_be_visible(timeout=15_000)
    await publication.locator("[data-bank-add]").click()
    cards = memory_block.locator("[data-memory-attached]")
    await expect(cards).to_have_count(2)
    await expect(publication).to_have_attribute("data-selected", "")
    await memory_block.locator("[data-memory-catalog]").click()
    await cards.last.locator("[data-memory-open]").click()
    published_editor = cards.last.locator("flows-agent-memory-resource-editor")
    await expect(published_editor.locator(".probe-input")).to_be_visible()
    config = await published_editor.evaluate("(el) => el.resource.config")
    assert config == {"publication_id": "ru-law"}
    await cards.last.locator("[data-memory-detach]").click()
    await cards.last.locator("[data-memory-detach]").click()
    await expect(cards).to_have_count(1)
    await expect(cards.first).to_contain_text(scope_info["namespace"])
