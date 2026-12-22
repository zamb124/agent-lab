from __future__ import annotations

from typing import Any

from core.clients.llm import setup_mock_responses
from core.context import require_context
from tests.flows._a2a_v1 import a2a_send_message
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state


def interrupt_kind_value(body) -> str:
    kind = body.kind
    if isinstance(kind, str):
        return kind
    return kind.value


def handoff_parent_child_configs(unique_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    parent_fid = f"ht-a2a-parent-{unique_id}"
    child_fid = f"ht-a2a-child-{unique_id}"
    parent = {
        "flow_id": parent_fid,
        "name": "Parent",
        "entry": "main",
        "nodes": {
            "main": {
                "node_type": "llm_node",
                "node_id": "parent_agent",
                "prompt": "parent",
                "llm": {"provider": "mock", "model": "mock-gpt-4"},
                "tools": [{"tool_id": "handoff_to_flow", "description": "Handoff"}],
            }
        },
        "edges": [{"from_node": "main", "to_node": None}],
    }
    child = {
        "flow_id": child_fid,
        "name": "Child",
        "entry": "main",
        "nodes": {
            "main": {
                "node_type": "llm_node",
                "node_id": "child_agent",
                "prompt": "child",
                "llm": {"provider": "mock", "model": "mock-gpt-4"},
                "tools": [
                    {"tool_id": "handback_to_parent", "description": "Handback"},
                    {"tool_id": "ask_user", "description": "Ask user"},
                ],
            }
        },
        "edges": [{"from_node": "main", "to_node": None}],
    }
    return parent, child


async def send_message(
    client, flow_id: str, context_id: str, content: str, task_id: str | None = None
):
    return await client.post(
        f"/flows/api/v1/{flow_id}",
        json=a2a_send_message(content, context_id=context_id, task_id=task_id),
    )


async def run_handoff(di, flow_id, unique_id, content, mock_responses, **extra):
    """Создаёт state, настраивает MockLLM, получает flow из flow_factory и запускает."""
    setup_mock_responses(response_queue=mock_responses)
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content=content,
        user_id=require_context().user.user_id, **extra,
    )
    flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
    return await run_flow(di=di, flow=flow, state=state)
