"""Lara runtime: MockLLM chooses skills/tools, platform services stay real."""

from __future__ import annotations

import json

import pytest

from tests.fixtures.auth import Principal
from tests.flows.agent_skills_harness import (
    LaraTurn,
    load_skills,
    text_response,
    tool_count,
    tool_json,
)
from tests.flows.fixtures.tools import captured_tool_names

pytestmark = [pytest.mark.usefixtures("app"), pytest.mark.timeout(180, func_only=True)]


@pytest.mark.asyncio
async def test_lara_networkle_branch_load_then_search_entities(
    lara_as_owner: LaraTurn,
    lara_networkle_search,
    mock_llm_capture,
) -> None:
    _, queue = lara_networkle_search
    result = await lara_as_owner("networkle", queue)
    search_body = tool_json(result.tool_results["networkle_search_entities"])
    hits = search_body.get("hits")
    assert isinstance(hits, list) and hits
    calls = await mock_llm_capture()
    assert "networkle_search_entities" not in captured_tool_names(calls[0])
    assert any("networkle_search_entities" in captured_tool_names(call) for call in calls[2:])


@pytest.mark.asyncio
async def test_lara_documents_branch_load_then_knowledge_search(
    lara_as_owner: LaraTurn,
    unique_id: str,
) -> None:
    namespace_id = f"lara_rt_docs_kb_{unique_id}"
    marker = f"lara-docs-kb-marker-{unique_id}"
    result = await lara_as_owner(
        "documents",
        [
            {
                "type": "tool_call",
                "tool": "load_agent_skill",
                "args": {"agent_skill_id": "documents-platform"},
            },
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "knowledge-rag"}},
            {
                "type": "tool_call",
                "tool": "rag_create_namespace",
                "args": {"name": namespace_id, "description": "Lara runtime Documents knowledge test"},
            },
            {
                "type": "tool_call",
                "tool": "rag_add_text",
                "args": {
                    "namespace_id": namespace_id,
                    "collection_id": "lara_runtime",
                    "text": f"Grounded Lara runtime knowledge {marker}",
                    "document_name": "lara-runtime.txt",
                },
            },
            {
                "type": "tool_call",
                "tool": "rag_search",
                "args": {
                    "namespace_id": namespace_id,
                    "collection_id": "lara_runtime",
                    "query": marker,
                    "limit": 5,
                },
            },
            {"type": "text", "content": f"Found Documents knowledge marker {marker}"},
        ]
    )
    search_body = tool_json(result.tool_results["rag_search"])
    results = search_body.get("results")
    assert isinstance(results, list) and results
    assert marker in json.dumps(results, ensure_ascii=False)


@pytest.mark.asyncio
async def test_lara_flows_branch_load_then_read_context(
    lara_as_owner: LaraTurn,
    lara_workspace: Principal,
    flows_service,
    flows_client,
    unique_id: str,
) -> None:
    _ = flows_service
    target_flow_id = f"lara_runtime_flow_{unique_id}"
    create = await flows_client.post(
        "/flows/api/v1/flows/",
        json={
            "flow_id": target_flow_id,
            "name": f"Lara Runtime Flow {unique_id}",
            "description": "Flow for Lara runtime tool checks",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "name": "Main",
                    "prompt": f"Initial prompt {unique_id}",
                    "tools": ["ask_user"],
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
            "variables": {},
            "tags": ["test", "lara"],
            "branches": {},
            "triggers": {},
            "resources": {},
        },
        headers=lara_workspace.headers,
    )
    assert create.status_code == 200, create.text
    result = await lara_as_owner(
        "flows",
        [
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "flows-platform"}},
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "flows-editor"}},
            {
                "type": "tool_call",
                "tool": "flows_read_context",
                "args": {"flow_id": target_flow_id, "branch_id": "base", "node_id": "main"},
            },
            {"type": "text", "content": "Read flow context"},
        ]
    )
    read_body = tool_json(result.tool_results["flows_read_context"])
    assert read_body.get("success") is True
    assert read_body.get("flow_id") == target_flow_id
    flow_summary = read_body.get("flow")
    assert isinstance(flow_summary, dict)
    assert "nodes" not in flow_summary
    assert "edges" not in flow_summary
    nodes_index = read_body.get("nodes_index")
    assert isinstance(nodes_index, list)
    assert any(isinstance(item, dict) and item.get("node_id") == "main" for item in nodes_index)
    node = read_body.get("node")
    assert isinstance(node, dict)
    assert node.get("prompt") == f"Initial prompt {unique_id}"


@pytest.mark.asyncio
async def test_lara_sync_branch_load_then_send_message(
    lara_employee: LaraTurn,
    lara_channel: str,
    flows_service,
    sync_service,
    unique_id: str,
) -> None:
    _ = flows_service, sync_service
    channel_id = lara_channel
    text = f"Lara Sync runtime message {unique_id}"
    result = await lara_employee(
        "sync",
        [
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "sync-platform"}},
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "sync-messaging"}},
            {
                "type": "tool_call",
                "tool": "sync_send_message",
                "args": {"channel_id": channel_id, "text": text},
            },
            {"type": "tool_call", "tool": "sync_list_messages", "args": {"channel_id": channel_id, "limit": 20}},
            {"type": "text", "content": "Sent sync message"},
        ]
    )
    send_body = tool_json(result.tool_results["sync_send_message"])
    assert send_body.get("channel_id") == channel_id
    assert isinstance(send_body.get("message_id"), str) and send_body["message_id"]
    list_body = tool_json(result.tool_results["sync_list_messages"])
    assert list_body.get("channel_id") == channel_id
    assert tool_count(list_body) >= 1


@pytest.mark.parametrize(
    "branch_id",
    ["console", "networkle", "flows", "sync", "documents", "worktracker"],
)
@pytest.mark.asyncio
async def test_lara_any_entry_can_load_cross_service_skill(
    lara_as_owner: LaraTurn,
    mock_llm_capture,
    branch_id: str,
) -> None:
    await lara_as_owner(
        branch_id,
        [
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "networkle"}},
            {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "networkle-entities"}},
            {"type": "text", "content": f"{branch_id} loaded NETWORKLE skills"},
        ]
    )
    calls = await mock_llm_capture()
    rounds = [names for call in calls if "load_agent_skill" in (names := captured_tool_names(call))]
    assert len(rounds) == 3
    assert "networkle_search_entities" not in rounds[0]
    assert "networkle_search_entities" not in rounds[1]
    assert "networkle_search_entities" in rounds[2]


@pytest.mark.asyncio
async def test_lara_console_explains_local_models_without_granting_tools(
    lara_as_owner: LaraTurn,
    mock_llm_capture,
) -> None:
    result = await lara_as_owner(
        "console",
        [*load_skills("inference-platform"), text_response("Откройте AI Router.")],
    )
    skill = tool_json(result.tool_results["load_agent_skill"])
    assert skill["agent_skill_id"] == "inference-platform"
    assert skill["tools_unlocked"] == []
    calls = await mock_llm_capture()
    rounds = [call for call in calls if "load_agent_skill" in captured_tool_names(call)]
    assert len(rounds) == 2
    assert captured_tool_names(rounds[0]) == captured_tool_names(rounds[1])
    assert "/ai-router/models" in json.dumps(rounds[1])


@pytest.mark.asyncio
async def test_lara_console_branch_ask_user_interrupts(
    lara_as_owner: LaraTurn,
) -> None:
    result = await lara_as_owner(
        "console", expect_interrupt=True, queue=[
            {
                "type": "tool_call",
                "tool": "ask_user",
                "args": {"question": "Какой раздел консоли открыть?"},
            }
        ]
    )

    assert result.interrupt is not None
    assert "консоли" in result.interrupt.question.lower()
