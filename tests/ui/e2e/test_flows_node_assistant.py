"""Browser contract for the assistant in a saved node. Scripted responses and opt-in live inference use the same UI."""

from __future__ import annotations

import json
import os

import pytest
from playwright.async_api import Page, Request, expect

from apps.flows.src.models.enums import NodeType
from core.types import require_json_object
from tests.flows.fixtures.editor_nodes import editor_scenario
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_api_get_flow,
    flows_chat_send_message,
    flows_code_editor_content,
    flows_e2e_ensure_canvas_layout,
    flows_open_editor,
    flows_open_node_editor,
    flows_seed_mock_llm,
)
from tests.ui.e2e_worker import ui_e2e_test_scope
from tests.ui.harness import AppUI


def _is_lara_message(request: Request) -> bool:
    return (
        "/api/v1/lara" in request.url
        and request.method == "POST"
        and "SendStreamingMessage" in (request.post_data or "")
    )


@pytest.mark.e2e
@pytest.mark.usefixtures("taskiq_worker")
@pytest.mark.asyncio
@pytest.mark.timeout(300)
@pytest.mark.parametrize("live", [False, pytest.param(True, marks=pytest.mark.network)], ids=["scripted", "live"])
@pytest.mark.parametrize("kind", [node.value for node in NodeType])
async def test_lara_node_change_requires_review(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
    kind: str, live: bool,
) -> None:
    page = ui_page_system
    network_scope = os.environ.get("TEST_LIVE_SCOPE") == ui_e2e_test_scope()
    if live != network_scope:
        pytest.skip("Requires a matching test stack and UI worker")
    flow_id = f"review_{unique_id}"
    graphs, patch = editor_scenario(kind, flow_id)
    branch = "code_helper" if kind in {"code", "map"} else "node_helper"
    field, value = next(iter(patch.items()))
    question = (
        f"Через инструменты редактора прочитай выбранную ноду и измени только поле {field}. "
        + f"Новое значение в JSON {json.dumps(value, ensure_ascii=False)}. "
        + "Создай карточку для подтверждения, пока не применяй."
    )
    node_id = "step"
    target = {"flow_id": flow_id, "node_id": node_id, "branch_id": "base"}

    async def saved_node() -> dict[str, object]:
        saved = require_json_object(await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id))
        return dict(require_json_object(require_json_object(saved["nodes"])[node_id]))

    created: list[str] = []
    try:
        for graph in graphs:
            graph_id = graph["flow_id"]
            assert isinstance(graph_id, str)
            _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, graph)
            created.append(graph_id)
        await flows_open_editor(page, flows_ui, flow_id)
        await flows_e2e_ensure_canvas_layout(page)
        panel = await flows_open_node_editor(page, node_id)
        before = await saved_node()
        await panel.locator(".panel-ai-btn").click()
        if not live:
            await flows_seed_mock_llm([
                {"type": "tool_call", "tool": "flows_get_node", "args": target},
                {"type": "tool_call", "tool": "flows_patch_node", "args": {
                    **target, "mode": "propose", "patch_json": json.dumps(patch),
                    "pending_action_id": None, "idempotency_key": None,
                }},
                {"type": "text", "content": "Проверьте изменение."},
            ])
        chat = "flows-node-ai-helper platform-flow-ui"
        async with page.expect_request(_is_lara_message) as event:
            await flows_chat_send_message(page, question, chat_selector=chat)
        request_body = require_json_object((await event.value).post_data_json)
        metadata = require_json_object(require_json_object(request_body["params"])["metadata"])
        assert metadata["branch"] == branch
        variables = require_json_object(metadata["variables"])
        assert variables["node_type"] == kind
        assert variables["editor_dirty"] is False
        assert {key: variables[key] for key in target} == target
        apply = page.locator(chat).get_by_text("Применить изменение", exact=True)
        await expect(apply).to_be_visible(timeout=180_000 if live else 55_000)
        assert await saved_node() == before
        await apply.click()
        await expect(page.locator(chat).get_by_text("Изменения применены", exact=True)).to_be_visible(timeout=20_000)
        if kind == "code":
            await expect(await flows_code_editor_content(page)).to_contain_text("ready", timeout=20_000)
        saved = await saved_node()
        assert {key: saved[key] for key in patch} == patch
        if kind == "code":
            assert saved["program_id"] != before["program_id"]
            await flows_open_editor(page, flows_ui, flow_id)
            _ = await flows_open_node_editor(page, node_id)
            await expect(await flows_code_editor_content(page)).to_contain_text("ready")
    finally:
        for graph_id in reversed(created):
            await flows_api_delete_flow(flows_ui.origin, auth_token_system, graph_id)
