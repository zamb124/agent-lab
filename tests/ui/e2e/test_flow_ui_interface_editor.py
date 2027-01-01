"""Playwright E2E: Interface editor workspace opens with toolbar, canvas, problems and switches modes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from playwright.async_api import Page, Route, expect

from core.a2a.client_tools import (
    CLIENT_TOOL_RESULTS_MEDIA_TYPE,
    ClientToolOutcome,
    ClientToolResultsMessage,
)
from core.types import parse_json_object, require_json_array, require_json_object
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.sandbox.evidence import observe
from tests.ui.e2e.flows_e2e_helpers import (
    FLOW_UI_COMPOSER_SELECTOR,
    INTERFACE_PAGE_TAB_SELECTOR,
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_api_get_flow,
    flows_chat_send_message,
    flows_doc_flow_id,
    flows_graph_payload,
    flows_interface_canvas_block,
    flows_interface_publish,
    flows_open_interface_editor_workspace,
    flows_reveal_activity,
    flows_switch_editor_workspace,
)
from tests.ui.harness import AppUI

pytestmark = pytest.mark.usefixtures("flows_service", "taskiq_worker")


@pytest.mark.timeout(300)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_flow_ui_interface_editor_opens_with_canvas_and_problems(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    page.set_default_timeout(45_000)
    flow_id = flows_doc_flow_id("iface_editor", unique_id)
    _ = await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_graph_payload(flow_id, name=f"Interface Editor {unique_id}"),
    )
    try:
        await flows_open_interface_editor_workspace(page, flows_ui, flow_id)
        editor = page.locator("flows-interface-editor").first
        await expect(editor).to_be_visible(timeout=30_000)
        toolbar = page.locator("flow-editor-page flows-interface-toolbar")
        await expect(toolbar).to_be_visible(timeout=30_000)
        await expect(
            toolbar.get_by_role("button", name=re.compile(r"^\s*(Undo|Отменить)\s*$"))
        ).to_be_visible(timeout=10_000)
        await expect(
            toolbar.get_by_role("button", name=re.compile(r"^\s*(Redo|Повторить)\s*$"))
        ).to_be_visible(timeout=10_000)
        await expect(toolbar.locator(".status")).to_have_count(0)
        await expect(page.locator("flows-editor-header .status-badge")).to_have_count(1)
        await expect(page.locator("flows-editor-header [data-action='publish']")).to_have_count(1)
        await expect(toolbar.locator("platform-button").filter(has_text=re.compile(r"^\s*(Publish|Опубликовать)\s*$"))).to_have_count(0)
        await expect(editor.locator(INTERFACE_PAGE_TAB_SELECTOR)).to_have_count(1, timeout=30_000)
        await expect(editor.locator("flows-interface-add-panel").first).to_be_visible(timeout=30_000)
        # Шаблон чата по умолчанию рендерится тем же <platform-flow-ui>, что и runtime.
        canvas = editor.locator(".canvas platform-flow-ui[editing]").first
        await expect(canvas).to_be_visible(timeout=30_000)
        await expect(flows_interface_canvas_block(page, "conversation")).to_have_count(1, timeout=30_000)
        await expect(flows_interface_canvas_block(page, "agent_identity")).to_have_count(1, timeout=30_000)
        await expect(editor.locator(".problems")).to_have_count(0)

        await flows_switch_editor_workspace(page, "logic")
        await expect(page.locator("flows-flow-canvas").first).to_be_visible(timeout=30_000)
        await expect(page.locator("flows-interface-editor")).to_have_count(0)
        await expect(page.locator("flow-editor-page flows-interface-toolbar")).to_have_count(0)

        await flows_switch_editor_workspace(page, "run")
        await expect(page.locator("flow-editor-page platform-flow-ui").first).to_be_visible(
            timeout=30_000
        )
        await expect(page.locator("flows-interface-editor")).to_have_count(0)

        await flows_switch_editor_workspace(page, "interface")
        await expect(page.locator("flows-interface-editor").first).to_be_visible(timeout=30_000)
        await expect(
            page.locator("flows-editor-header .row-center platform-segmented-control")
            .get_by_label("Interface", exact=True)
        ).to_have_attribute("data-active", "true", timeout=10_000)
        await expect(toolbar.locator("platform-field")).to_have_count(0)
        await page.locator("flows-editor-header").get_by_role(
            "button", name=re.compile(r"\bLara\b")
        ).click()
        drawer = page.locator("flow-ui-drawer")
        await expect(drawer).to_have_count(1)
        await expect(drawer).to_have_attribute("open", "")
        chat = drawer.locator('platform-flow-ui[flow-id="lara"]')
        await expect(chat.locator(FLOW_UI_COMPOSER_SELECTOR)).to_be_visible(timeout=30_000)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.timeout(300)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.parametrize("decision", ["apply", "reject"])
async def test_lara_reviews_interface_changes_in_the_shared_drawer(
    decision: str, request: pytest.FixtureRequest,
    mock_llm_redis: SeedMockLLM,
    flows_ui: AppUI, ui_page_system: Page,
    auth_token_system: str, unique_id: str, tmp_path: Path,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("iface_lara", unique_id)
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, flows_graph_payload(flow_id, name="Draft review"))
    target = {"flow_id": flow_id, "branch_id": "base"}

    async def saved() -> str:
        value = require_json_object(await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id))
        return json.dumps(value.get("interface"), sort_keys=True)

    initial = await saved()
    reply = "Страница добавлена в черновик." if decision == "apply" else "Изменение отклонено."
    changes = [{"op": "create_page", "page": {"page_id": "help", "title": "FAQ", "blocks": [
        {"type": "heading", "block_id": "help_title", "text": "How to order"}
    ]}}]

    async def seed_next_model_turn(route: Route) -> None:
        # Teach MockLLM the opaque revision returned by the real tab. Forward every request unchanged.
        try:
            if CLIENT_TOOL_RESULTS_MEDIA_TYPE not in (route.request.post_data or ""):
                return
            params = require_json_object(require_json_object(route.request.post_data_json)["params"])
            message = require_json_object(params["message"])
            part = require_json_object(require_json_array(message["parts"])[0])
            item, = ClientToolResultsMessage.model_validate(part["data"]).results
            if item.outcome == ClientToolOutcome.REJECTED:
                assert decision == "reject"
                return
            assert item.outcome == ClientToolOutcome.OK
            output = parse_json_object(item.output)
            if "revision" in output:
                await mock_llm_redis([
                    {"type": "tool_call", "tool": "flows_editor_propose_interface", "args": {
                        **target, "revision": output["revision"], "changes_json": json.dumps(changes),
                    }},
                    {"type": "text", "content": reply},
                ])
        finally:
            await route.continue_()

    try:
        await flows_open_interface_editor_workspace(page, flows_ui, flow_id)
        await expect(page.locator("flows-interface-add-panel")).to_be_visible()
        await page.locator("flows-editor-header").get_by_role("button", name=re.compile(r"\bLara\b")).click()
        _ = await page.route("**/api/v1/lara", seed_next_model_turn)
        await mock_llm_redis([
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "flows-platform"}},
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "flows-editor"}},
            {"type": "tool_call", "tool": "flows_editor_read_interface", "args": {
                **target, "page_id": None, "block_types": ["heading"],
            }},
        ])
        chat = 'flow-ui-drawer platform-flow-ui[flow-id="lara"]'
        async with page.expect_request(lambda r: "/api/v1/lara" in r.url and "SendStreamingMessage" in (r.post_data or "")) as sent:
            await flows_chat_send_message(page, "Добавь страницу FAQ с пояснением о заказе.", chat_selector=chat)
        params = require_json_object(require_json_object((await sent.value).post_data_json)["params"])
        metadata = require_json_object(params["metadata"])
        assert set(require_json_array(metadata["client_tools"])) == {
        "flows_editor_read_interface", "flows_editor_propose_interface", "platform_review_tool",
    }
        assert require_json_object(metadata["variables"])["screen"] == "flow_editor_interface"
        review = page.locator("flows-interface-editor platform-draft-review[active]")
        await expect(review.locator("summary")).to_contain_text("FAQ", timeout=65_000)
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(0)
        tabs = page.locator(INTERFACE_PAGE_TAB_SELECTOR)
        await expect(tabs).to_have_count(1)
        assert await saved() == initial
        if decision == "reject":
            await review.locator('[data-action="reject"] button').click()
            await expect(review).to_have_count(0)
            await expect(tabs).to_have_count(1)
            await page.locator("flows-editor-header").get_by_role("button", name=re.compile(r"\bLara\b")).click()
            await expect(page.locator(chat)).to_contain_text(reply, timeout=30_000)
            await expect(page.locator(chat).locator(".typing")).to_have_count(0, timeout=20_000)
            denied = page.locator(chat).locator('.fu-chip[data-status="rejected"]')
            await flows_reveal_activity(denied, timeout=10_000)
            await expect(denied).to_contain_text("Отклонено")
            assert await saved() == initial
            _ = await page.screenshot(path=tmp_path / "interface-reject.png", animations="disabled")
            observe(request, "declined", "flows_editor_propose_interface", "interface-reject")
            return
        _ = await page.screenshot(path=tmp_path / "interface-review.png", animations="disabled")
        await review.locator('[data-action="apply"] button').click()
        await expect(tabs).to_have_count(2)
        changed = page.locator("flows-interface-editor .frame[data-lara-change]")
        feedback = page.locator("flows-interface-editor .draft-feedback")
        await expect(changed).to_have_css("outline-style", "solid")
        await expect(feedback).to_contain_text("FAQ")
        _ = await page.screenshot(path=tmp_path / "interface-applied.png", animations="disabled")
        await expect(flows_interface_canvas_block(page, "heading")).to_contain_text("How to order")
        await page.locator("flows-interface-toolbar").get_by_role("button", name=re.compile(r"^(Undo|Отменить)$")).click()
        await expect(tabs).to_have_count(1)
        await expect(changed).to_have_count(0)
        await expect(feedback).to_have_count(0)
        _ = await page.screenshot(path=tmp_path / "interface-undo.png", animations="disabled")
        assert await saved() == initial
        redo = page.locator("flows-interface-toolbar").get_by_role("button", name=re.compile(r"^(Redo|Повторить)$"))
        await redo.click()
        await expect(tabs).to_have_count(2)
        await flows_interface_publish(page)
        assert "How to order" in await saved()
        await page.locator("flows-editor-header").get_by_role("button", name=re.compile(r"\bLara\b")).click()
        await expect(page.locator(chat)).to_contain_text(reply, timeout=30_000)
        await flows_open_interface_editor_workspace(page, flows_ui, flow_id)
        await expect(tabs).to_have_count(2)
        await tabs.filter(has_text="FAQ").click()
        await expect(flows_interface_canvas_block(page, "heading")).to_contain_text("How to order")
        _ = await page.screenshot(path=tmp_path / "interface-reopened.png", animations="disabled")
        observe(request, "browser", "flows_editor_read_interface", "interface-review")
        observe(request, "browser", "flows_editor_propose_interface", "interface-applied")
        observe(request, "accepted", "flows_editor_propose_interface", "interface-applied")
    finally:
        await page.unroute("**/api/v1/lara", seed_next_model_turn)
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
