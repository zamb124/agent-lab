"""
LlmNode + MockLLM matrix for gdocs_* against Google API emulator.

Мок только MockLLM. Live Google: test_google_docs_integration.py (-m network).
"""

from __future__ import annotations

from typing import Any

import pytest

from apps.flows.src.models import FlowConfig
from apps.flows.src.state import ExecutionState
from core.clients.google_docs_client import GoogleDocsClient
from tests.fixtures.google_api_emulator import GoogleApiEmulatorHandle
from tests.flows.core.tools.tool_messages import tool_payloads
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.state import workflow_state


@pytest.fixture()
def gdocs_client(google_api_emulator: GoogleApiEmulatorHandle) -> GoogleDocsClient:
    return GoogleDocsClient(access_token=google_api_emulator.oauth_token)


async def _run_single_tool_flow(
    unique_id: str,
    flow_suffix: str,
    tool_ids: list[str],
    tool_call_name: str,
    tool_call_args: dict[str, Any],
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    di,
) -> tuple[dict[str, Any], ExecutionState]:
    flow_id = f"gdocs_emu_{flow_suffix}_{unique_id}"
    flow_config = FlowConfig(
        flow_id=flow_id,
        name=f"GDocs emu {flow_suffix}",
        entry="agent",
        nodes={
            "agent": {
                "node_type": "llm_node",
                "prompt": "Ты агент для Google Docs.",
                "tools": [{"tool_id": tid} for tid in tool_ids],
                "llm": {"provider": "mock", "model": "mock-gpt-4"},
            }
        },
        edges=[],
    )
    mock_llm_with_queue(
        [
            {"type": "tool_call", "tool": tool_call_name, "args": tool_call_args},
            {"type": "text", "content": "Готово."},
        ]
    )
    flow = await di.flow_factory.create_flow(flow_config, tool_registry=di.tool_registry)
    state = workflow_state(
        user_id="system",
        flow_id=flow_id,
        unique_id=unique_id,
        content="Выполни",
        variables={"google_access_token": google_api_emulator.oauth_token},
    )
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow_id,
        branch_id=state.branch_id,
    )
    final_state = await flow.run(state)
    _ = await di.flow_factory.delete_flow(flow_id)
    return final_state, final_state


@pytest.mark.asyncio
async def test_create_document_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    di,
) -> None:
    _ = app
    result, state = await _run_single_tool_flow(
        unique_id,
        "create",
        ["gdocs_create_document"],
        "gdocs_create_document",
        {"title": f"Agent Doc {unique_id}"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert result["response"] == "Готово."
    payload = tool_payloads(state)[0]
    assert isinstance(payload["document_id"], str)


@pytest.mark.asyncio
async def test_read_append_insert_find_delete_share_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    gdocs_client: GoogleDocsClient,
    di,
) -> None:
    _ = app
    doc = await gdocs_client.create_document(f"Ops {unique_id}")
    doc_id = str(doc["documentId"])
    await gdocs_client.append_text(doc_id, "Hello world.")

    _, state = await _run_single_tool_flow(
        f"{unique_id}-read",
        "read",
        ["gdocs_read_document"],
        "gdocs_read_document",
        {"document_id": doc_id},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert "Hello world." in str(tool_payloads(state)[0]["text"])

    _, state = await _run_single_tool_flow(
        f"{unique_id}-ap",
        "append",
        ["gdocs_append_text"],
        "gdocs_append_text",
        {"document_id": doc_id, "text": " More."},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["document_id"] == doc_id

    _, state = await _run_single_tool_flow(
        f"{unique_id}-in",
        "insert",
        ["gdocs_insert_text"],
        "gdocs_insert_text",
        {"document_id": doc_id, "text": "X", "index": 1},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["document_id"] == doc_id

    _, state = await _run_single_tool_flow(
        f"{unique_id}-fr",
        "fr",
        ["gdocs_find_replace"],
        "gdocs_find_replace",
        {"document_id": doc_id, "find": "world", "replace": "planet"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert "occurrences_changed" in tool_payloads(state)[0]

    _, state = await _run_single_tool_flow(
        f"{unique_id}-del",
        "del",
        ["gdocs_delete_range"],
        "gdocs_delete_range",
        {"document_id": doc_id, "start_index": 1, "end_index": 2},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["document_id"] == doc_id

    _, state = await _run_single_tool_flow(
        f"{unique_id}-sh",
        "share",
        ["gdocs_share_document"],
        "gdocs_share_document",
        {"document_id": doc_id, "anyone": True, "role": "reader"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["document_id"] == doc_id
