"""Browser contract for the assistant in the live editor. Each review uses a private MockLLM queue."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.async_api import Page, Request, expect

from apps.flows.src.models.enums import NodeType
from core.types import JsonObject, require_json_array, require_json_object
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.flows.agent_skills_harness import text_response, tool_call
from tests.flows.fixtures.editor_nodes import editor_scenario, seed_editor
from tests.sandbox.evidence import observe
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_api_get_flow,
    flows_chat_send_message,
    flows_chat_wait_reply,
    flows_code_editor_content,
    flows_drop_node,
    flows_open_editor,
    flows_open_node_editor,
    flows_publish_editor,
    flows_reveal_activity,
    flows_set_code_node_source,
)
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
@pytest.mark.parametrize(("kind", "unpublished"), [
    *(pytest.param(node.value, False, id=node.value) for node in NodeType),
    pytest.param("code", True, id="code-unpublished"),
])
async def test_lara_node_change_requires_review(
    mock_llm_redis: SeedMockLLM,
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
    kind: str, unpublished: bool, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    flow_id = f"review_{unique_id}"
    graphs, patch = editor_scenario(kind, flow_id)
    branch = "code_helper" if kind in {"code", "map"} else "node_helper"
    field, value = next(iter(patch.items()))
    question = (
        f"Через инструменты редактора прочитай выбранную ноду и измени только поле {field}. "
        + f"Новое значение в JSON {json.dumps(value, ensure_ascii=False)}. "
        + "Покажи предложение для подтверждения."
    )

    async def saved_node() -> JsonObject | None:
        saved = require_json_object(await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id))
        nodes = require_json_object(saved["nodes"])
        return require_json_object(nodes[node_id]) if node_id in nodes else None

    created: list[str] = []
    try:
        for graph in graphs:
            graph_id = graph["flow_id"]
            assert isinstance(graph_id, str)
            _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, graph)
            created.append(graph_id)
        await flows_open_editor(page, flows_ui, flow_id)
        node_id = await flows_drop_node(page, "code", x=520, y=320) if unpublished else "step"
        target = {"flow_id": flow_id, "node_id": node_id, "branch_id": "base"}
        panel = await flows_open_node_editor(page, node_id)
        before = await saved_node()
        assert (before is None) is unpublished
        draft_code = "async def run(args, state):\n    return {'status': 'unpublished'}"
        if kind == "code":
            await flows_set_code_node_source(page, draft_code)
        await panel.locator(".panel-ai-btn").click()
        await seed_editor(mock_llm_redis, flow_id, node_id, patch)
        chat = "flows-node-ai-helper platform-flow-ui"
        async with page.expect_request(_is_lara_message) as event:
            await flows_chat_send_message(page, question, chat_selector=chat)
        request_body = require_json_object((await event.value).post_data_json)
        metadata = require_json_object(require_json_object(request_body["params"])["metadata"])
        assert metadata["branch"] == branch
        variables = require_json_object(metadata["variables"])
        assert variables["node_type"] == kind
        assert variables["editor_dirty"] is (kind == "code")
        assert "unpublished" not in json.dumps(variables)
        names = require_json_array(metadata["client_tools"])
        assert "flows_get_node" in names and "flows_patch_node" in names
        assert {key: variables[key] for key in target} == target
        conversation = page.locator(chat)
        review = panel.locator("platform-draft-review[active]")
        await expect(review).to_be_visible(timeout=55_000)
        await expect(page.locator("platform-confirm-modal[open]")).to_have_count(0)
        feedback = panel.locator('.draft-feedback[slot="header-status"]')
        highlight = panel.locator("flows-property-panel [data-lara-change]")
        await expect(feedback).to_have_count(0)
        await expect(highlight).to_have_count(0)
        await expect(review.locator('[data-action="apply"] button')).to_be_enabled()
        initial = None
        if kind == "code":
            await expect(panel.locator(".editor-header.proposal")).to_be_visible()
            await expect(panel.locator(".toolbar-start-wrap")).not_to_be_visible()
            await expect(panel.locator(".cm-lara-removed").first).to_contain_text("unpublished")
            await expect(panel.locator(".cm-lara-addition").first).to_contain_text("ready")
            await expect((await flows_code_editor_content(page)).locator(".cm-line").last).to_contain_text("unpublished")
            header = panel.locator(".editor-header.proposal")
            initial = await header.bounding_box()
            assert initial
        prefix = "lara-node" if kind == "code" and not unpublished else f"lara-node-{kind}"
        _ = await page.screenshot(path=tmp_path / f"{prefix}-review.png", animations="disabled")
        observe(request, "browser", "flows_get_node", f"{prefix}-review")
        assert await saved_node() == before

        async def repeat_proposal() -> None:
            await seed_editor(mock_llm_redis, flow_id, node_id, patch)
            await flows_chat_send_message(page, question, chat_selector=chat)
            await expect(review).to_be_visible(timeout=55_000)
            await expect(panel.locator(".cm-lara-removed").first).to_contain_text("unpublished")
            await expect(panel.locator(".cm-lara-addition").first).to_contain_text("ready")
            await expect(review.locator('[data-action="apply"] button')).to_be_enabled()
            assert await saved_node() == before

        if kind == "code" and not unpublished:
            await review.locator('[data-action="reject"] button').click()
            _ = await flows_chat_wait_reply(conversation, "Проверьте изменение.", timeout=20_000)
            await expect(panel.locator(".toolbar-start-wrap")).to_be_visible()
            await expect(panel.locator("platform-draft-review[active], .draft-feedback, .cm-lara-line")).to_have_count(0)
            await expect((await flows_code_editor_content(page)).locator(".cm-line")).to_have_text(draft_code.splitlines())
            await expect(conversation.locator('.fu-chip[data-kind="tool"][data-status="rejected"]')).to_have_count(1)
            assert await saved_node() == before
            _ = await page.screenshot(path=tmp_path / "lara-node-code-declined.png", animations="disabled")
            observe(request, "declined", "flows_patch_node", "lara-node-code-declined")
            await repeat_proposal()
        await review.locator('[data-action="apply"] button').click()
        _ = await flows_chat_wait_reply(conversation, "Проверьте изменение.", timeout=20_000)
        await expect(review).to_have_count(0)
        await expect(conversation.locator(".typing")).to_have_count(0, timeout=20_000)
        await expect(panel.locator(".cm-lara-addition, .cm-lara-removed")).to_have_count(0)
        await expect(feedback).to_be_visible()
        await expect(feedback).to_contain_text("Lara")
        if kind != "code":
            await expect(highlight).to_be_visible()
            await expect(highlight).to_have_css("outline-style", "solid")
        if kind == "code":
            await expect(panel.locator(".toolbar-start-wrap")).to_be_visible()
            content = await flows_code_editor_content(page)
            await expect(content.locator(".cm-lara-line").first).to_contain_text("ready", timeout=20_000)
            await expect(content.locator(".cm-line:not(.cm-lara-line)").first).to_contain_text("async def")
            hint = panel.locator('platform-help-hint:has([data-debug="start"]) .hint-root')
            await expect(hint).to_have_attribute("aria-expanded", "false")
            restored = await panel.locator(".editor-header").bounding_box()
            assert restored and initial and abs(initial["y"] - restored["y"]) <= 2
        _ = await page.screenshot(path=tmp_path / f"{prefix}-applied.png", animations="disabled")
        observe(request, "browser", "flows_patch_node", f"{prefix}-applied")
        observe(request, "accepted", "flows_patch_node", f"{prefix}-applied")
        if kind == "code":
            await feedback.get_by_role("button").click()
            content = await flows_code_editor_content(page)
            await expect(content).to_contain_text("unpublished")
            await expect(content.locator(".cm-lara-line")).to_have_count(0)
            await expect(highlight).to_have_count(0)
            await expect(feedback).to_have_count(0)
            assert await saved_node() == before
            await expect(panel.locator(".toolbar-start-wrap")).to_be_visible()
            await expect(content.locator(".cm-line")).to_have_text(draft_code.splitlines())
            undo = "lara-node-undo" if unpublished else "lara-node-code-restored"
            _ = await page.screenshot(path=tmp_path / f"{undo}.png", animations="disabled")
            observe(request, "undo", "flows_patch_node", undo)
            if unpublished:
                return
            await repeat_proposal()
            await review.locator('[data-action="apply"] button').click()
            _ = await flows_chat_wait_reply(conversation, "Проверьте изменение.", timeout=20_000)
            await expect(content.locator(".cm-lara-line").first).to_contain_text("ready")
            await expect(review).to_have_count(0)
        assert await saved_node() == before
        await flows_publish_editor(page)
        saved = await saved_node()
        assert saved and {key: saved[key] for key in patch} == patch
        if kind == "code":
            assert saved["program_id"] and (before is None or saved["program_id"] != before["program_id"])
            await flows_open_editor(page, flows_ui, flow_id)
            _ = await flows_open_node_editor(page, node_id)
            reopened = await flows_code_editor_content(page)
            await expect(reopened).to_contain_text("ready")
            await expect(reopened.locator(".cm-lara-line")).to_have_count(0)
            await expect(panel.locator(".editor-header.proposal")).to_have_count(0)
            _ = await page.screenshot(path=tmp_path / "lara-node-reopened.png", animations="disabled")
            observe(request, "highlight", "flows_patch_node", "lara-node-applied")
            observe(request, "reopened", "flows_patch_node", "lara-node-reopened")
    finally:
        for graph_id in reversed(created):
            await flows_api_delete_flow(flows_ui.origin, auth_token_system, graph_id)


@pytest.mark.e2e
@pytest.mark.asyncio
@pytest.mark.usefixtures("taskiq_worker")
@pytest.mark.timeout(120)
@pytest.mark.parametrize("outcome", ["error", "rejected"])
async def test_lara_keeps_code_on_failed_or_declined_change(
    mock_llm_redis: SeedMockLLM, flows_ui: AppUI, ui_page_system: Page, auth_token_system: str,
    unique_id: str, outcome: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    flow_id = f"decision_{unique_id}"
    graphs, patch = editor_scenario("code", flow_id)
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, graphs[0])
    try:
        await flows_open_editor(page, flows_ui, flow_id)
        panel = await flows_open_node_editor(page, "step")
        await flows_set_code_node_source(page, "async def run(args, state):\n    return 'original draft'")
        await panel.locator(".panel-ai-btn").click()
        selector = "flows-node-ai-helper platform-flow-ui"
        chat = page.locator(selector)
        if outcome == "error":
            reply = "Не удалось прочитать ноду. Черновик остался без изменений."
            await mock_llm_redis([
                tool_call("flows_get_node", flow_id=flow_id, branch_id="base", node_id="missing"),
                text_response(reply),
            ])
        else:
            reply = "Правка отклонена. Черновик остался без изменений."
            await mock_llm_redis([
                tool_call("flows_get_node", flow_id=flow_id, branch_id="base", node_id="step"),
                tool_call("flows_patch_node", flow_id=flow_id, branch_id="base", node_id="step",
                          mode="propose", patch_json=json.dumps(patch)),
                text_response(reply),
            ])
        await flows_chat_send_message(page, "Предложи правку кода открытой ноды", chat_selector=selector)
        if outcome == "rejected":
            reject = panel.locator('platform-draft-review[active] [data-action="reject"] button')
            await expect(reject).to_be_visible(timeout=35_000)
            await reject.click()
        _ = await flows_chat_wait_reply(chat, reply, timeout=40_000)
        await expect(panel.locator(".toolbar-start-wrap")).to_be_visible()
        await expect(panel.locator("platform-draft-review[active], .draft-feedback, .cm-lara-line")).to_have_count(0)
        await expect(await flows_code_editor_content(page)).to_contain_text("original draft")
        await expect(chat.locator(".typing")).to_have_count(0, timeout=20_000)
        step = chat.locator(f'.fu-chip[data-kind="tool"][data-status="{outcome}"]')
        await flows_reveal_activity(step, timeout=10_000)
        await expect(step).to_contain_text("Отклонено" if outcome == "rejected" else "Не удалось выполнить")
        await expect(chat).not_to_contain_text("ValueError")
        _ = await chat.screenshot(path=tmp_path / f"decision-{outcome}.png", animations="disabled")
        if outcome == "rejected":
            observe(request, "declined", "flows_patch_node", "decision-rejected")
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
