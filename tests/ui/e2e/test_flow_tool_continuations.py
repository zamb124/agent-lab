"""A handoff is a pause. Verify the receiving party and the next visible turn."""

from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.fixtures.llm_runtime import SeedMockLLM
from tests.flows.agent_skills_harness import text_response, tool_call
from tests.sandbox.evidence import observe
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_llm_payload,
    flows_open_chat_page,
)
from tests.ui.e2e.hitl_e2e_bridge import (
    EXAMPLE_REACT_ID,
    GREEN_GARDEN_HITL_MESSAGE,
    HITL_BRANCH_REACT,
    hitl_open_react_branch_chat,
    hitl_operator_claim_and_complete,
    hitl_return_to_chat_session,
    hitl_trigger_deterministic,
)
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.usefixtures("taskiq_worker", "flows_service")]


@pytest.mark.timeout(140)
async def test_builtin_handoff_question_returns_to_parent(
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    auth_token_system: str, unique_id: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    parent, child = f"orders_{unique_id}", f"returns_{unique_id}"
    chat = page.locator("flows-chat-page platform-flow-ui")
    created: list[str] = []
    try:
        for flow_id, name, tool in (
            (child, "Отдел возвратов", "handback_to_parent"), (parent, "Мои заказы", "handoff_to_flow"),
        ):
            _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, flows_llm_payload(
                flow_id, name=name, prompt=name, tools=[{"tool_id": tool}, {"tool_id": "ask_user"}],
            ))
            created.append(flow_id)
        await flows_open_chat_page(page, flows_ui, parent)
        await flows_chat_wait_ready(page)
        question, answer = "Какой номер заказа указан в чеке?", "Оформили возврат заказа 521."
        await mock_llm_redis([
            tool_call("handoff_to_flow", target_flow_id=child, variables={}),
            tool_call("ask_user", question=question),
            tool_call("handback_to_parent", response="Заявка на возврат принята.", variables={"order": "521"}),
            text_response("Заявка зарегистрирована."),
        ])
        await flows_chat_send_message(page, "Помоги оформить возврат")
        await expect(chat.get_by_text(question, exact=True)).to_be_visible(timeout=30_000)
        await expect(chat).not_to_contain_text(child)
        _ = await chat.screenshot(path=tmp_path / "drawer-handoff.png", animations="disabled")
        observe(request, "configured", "handoff_to_flow", "drawer-handoff")
        await flows_chat_send_message(page, "521")
        await expect(chat.get_by_text("Заявка на возврат принята.", exact=True)).to_be_visible(timeout=20_000)
        await mock_llm_redis([text_response(answer)])
        await flows_chat_send_message(page, "Подтверди номер заказа.")
        await expect(chat.get_by_text(answer, exact=True)).to_be_visible(timeout=30_000)
        await expect(chat.locator(".typing")).to_have_count(0, timeout=15_000)
        _ = await chat.screenshot(path=tmp_path / "drawer-handback.png", animations="disabled")
        observe(request, "configured", "handback_to_parent", "drawer-handback")
    finally:
        for flow_id in reversed(created):
            await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.timeout(170)
@pytest.mark.sandbox_vm
@pytest.mark.usefixtures("hitl_demo_ready")
async def test_builtin_operator_reply_survives_reopen(
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    auth_token_system: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    await mock_llm_redis([tool_call(
        "hitl_operator_task", question=GREEN_GARDEN_HITL_MESSAGE, task_title="Возврат без чека",
        assignee_queue="example_hitl", handoff_mode="single_reply",
    )])
    await hitl_open_react_branch_chat(page, flows_ui, branch_id=HITL_BRANCH_REACT)
    item = await hitl_trigger_deterministic(page, GREEN_GARDEN_HITL_MESSAGE)
    chat = page.locator("flows-chat-page platform-flow-ui")
    await expect(chat.locator(".input-required-banner").first).to_be_visible(timeout=20_000)
    _ = await chat.screenshot(path=tmp_path / "drawer-operator.png", animations="disabled")
    reply = "Можно оформить возврат по номеру заказа."
    await hitl_operator_claim_and_complete(flows_ui.origin, auth_token_system, item, reply)
    await hitl_return_to_chat_session(
        page, origin=flows_ui.origin, auth_token=auth_token_system, work_item_id=item,
        flows_ui=flows_ui, flow_id=EXAMPLE_REACT_ID, expect_operator_text=reply,
    )
    await expect(chat.get_by_text(reply, exact=True)).to_have_count(1, timeout=15_000)
    await expect(chat.get_by_text(reply, exact=True)).to_be_visible(timeout=30_000)
    await expect(chat.locator(".input-required-banner")).to_have_count(0)
    _ = await chat.screenshot(path=tmp_path / "drawer-operator-answer.png", animations="disabled")
    observe(request, "configured", "hitl_operator_task", "drawer-operator-answer")
