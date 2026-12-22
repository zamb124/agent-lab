"""Приёмочная спека capture_scope селектора в редакторе памяти агента (scopes.mdc).

Проверяет на живом стеке в Chromium:
1. Enum-поле «Чья память пополняется» рендерится в карточке memory-ресурса
   с тремя опциями триумвирата (агент/собеседник/сессия) и дефолтом agent.
2. Выбор «Собеседника» пишет capture_scope=user в config ресурса ветки —
   конфигурация доезжает до branchData без ручного редактирования JSON.
3. Выбор переживает повторное открытие редактора — честное roundtrip-состояние.
"""

from __future__ import annotations

import asyncio

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_drop_resource_type,
    flows_llm_payload,
    flows_open_editor,
    flows_open_node_editor,
)
from tests.ui.harness import AppUI

_DESKTOP = ViewportSize(width=1440, height=900)

_SCOPE_ENUM_INDEX = 1  # в settings-слоте enum-поля: recall_budget первым, capture_scope вторым


@pytest.mark.no_test_doubles
@pytest.mark.asyncio
@pytest.mark.timeout(180, func_only=True)
async def test_capture_scope_selector_in_memory_resource_editor(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("capture_scope", unique_id)
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(flow_id, name="Агент скоупов", prompt="Отвечай кратко."),
    )
    await flows_open_editor(page, flows_ui, flow_id, layout="canvas")
    await page.set_viewport_size(_DESKTOP)

    memory_node_id = await flows_drop_resource_type(
        page, "agent_memory", x=640, y=420, config={"namespace": ""}
    )
    # Канонизация формы (type → node_type/resource_type) — как в transition-спеке.
    await page.locator("flows-flow-canvas").first.evaluate(
        """
        (el, nodeId) => {
            const data = el._branchData();
            const nodes = { ...(data.nodes || {}) };
            const resources = { ...(data.resources || {}) };
            const node = nodes[nodeId];
            if (node && typeof node.node_type !== 'string' && typeof node.type === 'string') {
                const { type, ...rest } = node;
                nodes[nodeId] = { ...rest, node_type: type };
            }
            for (const [rid, res] of Object.entries(resources)) {
                if (res && typeof res === 'object' && typeof res.resource_type !== 'string' && typeof res.type === 'string') {
                    const { type, ...rest } = res;
                    resources[rid] = { ...rest, resource_id: rid, resource_type: type };
                }
            }
            el._editor.updateBranchData({ data: { ...data, nodes, resources } });
        }
        """,
        memory_node_id,
    )
    await flows_open_node_editor(page, memory_node_id)

    memory_editor = page.locator("flows-agent-memory-resource-editor:visible").last
    await expect(memory_editor).to_be_visible(timeout=30_000)

    # 1. Enum-поле capture_scope рендерится среди enum-полей settings-слота.
    enum_fields = memory_editor.locator("platform-field[type='enum']")
    await expect(enum_fields.first).to_be_visible(timeout=15_000)
    enum_count = await enum_fields.count()
    assert enum_count >= 2, f"ожидалось >=2 enum-поля (recall_budget, capture_scope), найдено {enum_count}"

    # Идентифицируем capture_scope по лейблу i18n — не по позиции.
    capture_field = memory_editor.locator("platform-field[type='enum']").filter(
        has_text=""
    ).nth(_SCOPE_ENUM_INDEX)
    labels = await memory_editor.locator("platform-field[type='enum']").evaluate_all(
        """(els) => els.map((el) => el.label || '')"""
    )
    assert any("память пополняется" in str(label).lower() or "memory" in str(label).lower() for label in labels), (
        f"capture_scope enum не найден среди лейблов: {labels}"
    )
    idx = next(
        i for i, label in enumerate(labels)
        if "память пополняется" in str(label).lower() or "whose memory" in str(label).lower()
    )
    capture_field = memory_editor.locator("platform-field[type='enum']").nth(idx)

    # 2. Три опции триумвирата в config values.
    values = await capture_field.evaluate(
        """(el) => (el.config && Array.isArray(el.config.values)) ? el.config.values.map((v) => v.value) : []"""
    )
    assert sorted(values) == ["agent", "session", "user"], f"опции capture_scope: {values}"

    # 3. Дефолт — agent.
    current = await capture_field.evaluate("(el) => el.value")
    assert current == "agent", f"дефолт capture_scope: {current!r}"

    # 4. Выбор «user» — как пользователь: value + change событие.
    await capture_field.evaluate(
        """
        (el) => {
            el.value = 'user';
            el.dispatchEvent(new CustomEvent('change', {
                detail: { value: 'user' }, bubbles: true, composed: true,
            }));
        }
        """
    )
    # 5. patch доехал до branchData: config.capture_scope === 'user' (ручной poll —
    # expect.poll отсутствует в python playwright).
    deadline = asyncio.get_running_loop().time() + 10.0
    patched: object = None
    while asyncio.get_running_loop().time() < deadline:
        patched = await page.locator("flows-flow-canvas").first.evaluate(
            """(el) => {
                const data = el._branchData();
                const res = Object.values(data.resources || {})[0];
                return res && res.config ? res.config.capture_scope : null;
            }"""
        )
        if patched == "user":
            break
        await asyncio.sleep(0.25)
    assert patched == "user", f"capture_scope в branchData: {patched!r}"

    # 6. Roundtrip: переоткрытие редактора показывает выбранное значение.
    await flows_open_node_editor(page, memory_node_id)
    memory_editor2 = page.locator("flows-agent-memory-resource-editor:visible").last
    await expect(memory_editor2).to_be_visible(timeout=15_000)
    labels2 = await memory_editor2.locator("platform-field[type='enum']").evaluate_all(
        """(els) => els.map((el) => el.label || '')"""
    )
    idx2 = next(
        i for i, label in enumerate(labels2)
        if "память пополняется" in str(label).lower() or "whose memory" in str(label).lower()
    )
    capture_field2 = memory_editor2.locator("platform-field[type='enum']").nth(idx2)
    reopened = await capture_field2.evaluate("(el) => el.value")
    assert reopened == "user", f"roundtrip capture_scope: {reopened!r}"
