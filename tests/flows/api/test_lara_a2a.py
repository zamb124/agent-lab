"""A2A contract for Lara: stream path, skill load, real domain tool."""

from __future__ import annotations

import json

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
)
from tests.fixtures.auth import Principal
from tests.flows._a2a_v1 import a2a_send_streaming_message, parse_sse
from tests.flows.agent_skills_harness import MockLLMQueue


def _event_state(event: dict[str, object]) -> str:
    result = event.get("result")
    if not isinstance(result, dict):
        return ""
    status_update = result.get("statusUpdate")
    if not isinstance(status_update, dict):
        return ""
    status = status_update.get("status")
    if not isinstance(status, dict):
        return ""
    state = status.get("state")
    return state if isinstance(state, str) else ""


@pytest.mark.asyncio
async def test_lara_a2a_stream_loads_skill_and_runs_networkle_tool(
    client,
    di: FlowsDi,
    lara_workspace: Principal,
    lara_networkle_search,
    mock_llm_with_queue: MockLLMQueue,
    unique_id: str,
) -> None:
    marker, queue = lara_networkle_search
    async with lara_workspace.context():
        flow = await di.flow_factory.get_flow("lara", branch_id="networkle", tool_registry=di.tool_registry)
        assert isinstance(flow, Flow)
        main_node = flow.nodes["main"]
        assert isinstance(main_node, LlmNode)
        assert main_node.agent_skill_ids == list(LARA_PLATFORM_SKILL_ROOTS)
        pre_tools = {tool.name for tool in await main_node.get_tools(None)}
        assert "load_agent_skill" in pre_tools, pre_tools
        assert "ask_user" in pre_tools

    _ = mock_llm_with_queue(queue)
    context_id = f"lara-a2a-{unique_id}"
    response = await client.post(
        "/flows/api/v1/lara",
        headers=lara_workspace.headers,
        json=a2a_send_streaming_message(
            f"Find {marker}", context_id=context_id, metadata={"branch": "networkle"}, rpc_id=context_id,
        ),
    )
    assert response.status_code == 200, response.text
    assert "text/event-stream" in response.headers.get("content-type", "")
    events = parse_sse(response.text)
    events_text = json.dumps(events, ensure_ascii=False)
    assert any(_event_state(event) == "TASK_STATE_COMPLETED" for event in events), events_text
    assert "SkillActivity" in events_text or "skill_activity" in events_text, events_text
    assert "networkle_search_entities" in events_text
    assert marker in events_text
