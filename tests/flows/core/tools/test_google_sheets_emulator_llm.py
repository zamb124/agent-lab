"""
LlmNode + MockLLM matrix for sheets_* against Google API emulator.

Мок только MockLLM. Flow/tools/clients/HTTP — реальные (эмулятор).
Live Google: tests/flows/core/tools/test_google_sheets_integration.py (-m network).
"""

from __future__ import annotations

from typing import Any

import pytest

from apps.flows.src.models import FlowConfig
from apps.flows.src.state import ExecutionState
from core.clients.google_sheets_client import GoogleSheetsClient
from tests.fixtures.google_api_emulator import GoogleApiEmulatorHandle
from tests.flows.core.tools.tool_messages import tool_payloads
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.state import workflow_state


@pytest.fixture()
def sheets_client(google_api_emulator: GoogleApiEmulatorHandle) -> GoogleSheetsClient:
    return GoogleSheetsClient(access_token=google_api_emulator.oauth_token)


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
    flow_id = f"sheets_emu_{flow_suffix}_{unique_id}"
    flow_config = FlowConfig(
        flow_id=flow_id,
        name=f"Sheets emu {flow_suffix}",
        entry="agent",
        nodes={
            "agent": {
                "node_type": "llm_node",
                "prompt": "Ты агент для Google Sheets.",
                "tools": [{"tool_id": tid} for tid in tool_ids],
                "llm": {"provider": "mock", "model": "mock-gpt-4"},
            }
        },
        edges=[],
    )
    await FlowConfig.create_version(flow_config)
    mock_llm_with_queue(
        [
            {"type": "tool_call", "tool": tool_call_name, "args": tool_call_args},
            {"type": "text", "content": "Готово."},
        ]
    )
    flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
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
    await FlowConfig.delete_by_flow_id(flow_id)
    return final_state, final_state


@pytest.mark.asyncio
async def test_create_spreadsheet_via_llm_node(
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
        ["sheets_create_spreadsheet"],
        "sheets_create_spreadsheet",
        {"title": f"Agent Sheets {unique_id}", "sheet_titles": ["Main"]},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert result["response"] == "Готово."
    payload = tool_payloads(state)[0]
    assert isinstance(payload["spreadsheet_id"], str)


@pytest.mark.asyncio
async def test_get_metadata_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    sheets_client: GoogleSheetsClient,
    di,
) -> None:
    _ = app
    book = await sheets_client.create_spreadsheet(f"Meta {unique_id}")
    result, state = await _run_single_tool_flow(
        unique_id,
        "meta",
        ["sheets_get_metadata"],
        "sheets_get_metadata",
        {"spreadsheet_id": book.spreadsheet_id},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert result["response"] == "Готово."
    payload = tool_payloads(state)[0]
    assert payload["spreadsheet_id"] == book.spreadsheet_id


@pytest.mark.asyncio
async def test_list_sheets_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    sheets_client: GoogleSheetsClient,
    di,
) -> None:
    _ = app
    book = await sheets_client.create_spreadsheet(
        f"List {unique_id}", sheet_titles=["Alpha", "Beta"]
    )
    result, state = await _run_single_tool_flow(
        unique_id,
        "list",
        ["sheets_list_sheets"],
        "sheets_list_sheets",
        {"spreadsheet_id": book.spreadsheet_id},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    titles = tool_payloads(state)[0]["titles"]
    assert "Alpha" in titles and "Beta" in titles


@pytest.mark.asyncio
async def test_get_and_batch_get_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    sheets_client: GoogleSheetsClient,
    di,
) -> None:
    _ = app
    book = await sheets_client.create_spreadsheet(f"Get {unique_id}")
    await sheets_client.update_values(
        book.spreadsheet_id, "Sheet1!A1:B1", [["hello", unique_id]]
    )
    result, state = await _run_single_tool_flow(
        unique_id,
        "get",
        ["sheets_get_values"],
        "sheets_get_values",
        {"spreadsheet_id": book.spreadsheet_id, "range": "Sheet1!A1:B1"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["values"] == [["hello", unique_id]]

    result, state = await _run_single_tool_flow(
        f"{unique_id}-bg",
        "bget",
        ["sheets_batch_get_values"],
        "sheets_batch_get_values",
        {
            "spreadsheet_id": book.spreadsheet_id,
            "ranges": ["Sheet1!A1", "Sheet1!B1"],
        },
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert len(tool_payloads(state)[0]["value_ranges"]) == 2


@pytest.mark.asyncio
async def test_update_batch_update_append_clear_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    sheets_client: GoogleSheetsClient,
    di,
) -> None:
    _ = app
    book = await sheets_client.create_spreadsheet(f"Write {unique_id}")
    sid = book.spreadsheet_id

    _, state = await _run_single_tool_flow(
        f"{unique_id}-u",
        "upd",
        ["sheets_update_values"],
        "sheets_update_values",
        {
            "spreadsheet_id": sid,
            "range": "Sheet1!A1:B1",
            "values": [["a", "b"]],
            "value_input_option": "RAW",
        },
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["spreadsheet_id"] == sid

    _, state = await _run_single_tool_flow(
        f"{unique_id}-bu",
        "bupd",
        ["sheets_batch_update_values"],
        "sheets_batch_update_values",
        {
            "spreadsheet_id": sid,
            "data": [{"range": "Sheet1!C1", "values": [["c"]]}],
            "value_input_option": "RAW",
        },
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["spreadsheet_id"] == sid

    _, state = await _run_single_tool_flow(
        f"{unique_id}-ap",
        "append",
        ["sheets_append_rows"],
        "sheets_append_rows",
        {
            "spreadsheet_id": sid,
            "range": "Sheet1!A:C",
            "values": [["x", "y", "z"]],
            "value_input_option": "RAW",
        },
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["spreadsheet_id"] == sid

    _, state = await _run_single_tool_flow(
        f"{unique_id}-cl",
        "clear",
        ["sheets_clear_values"],
        "sheets_clear_values",
        {"spreadsheet_id": sid, "range": "Sheet1!A1"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["spreadsheet_id"] == sid

    _, state = await _run_single_tool_flow(
        f"{unique_id}-bc",
        "bclear",
        ["sheets_batch_clear_values"],
        "sheets_batch_clear_values",
        {"spreadsheet_id": sid, "ranges": ["Sheet1!B1", "Sheet1!C1"]},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["spreadsheet_id"] == sid


@pytest.mark.asyncio
async def test_share_and_structure_via_llm_node(
    app: object,
    unique_id: str,
    mock_llm_with_queue: Any,
    google_api_emulator: GoogleApiEmulatorHandle,
    sheets_client: GoogleSheetsClient,
    di,
) -> None:
    _ = app
    book = await sheets_client.create_spreadsheet(f"Struct {unique_id}")
    sid = book.spreadsheet_id

    _, state = await _run_single_tool_flow(
        f"{unique_id}-sh",
        "share",
        ["sheets_share"],
        "sheets_share",
        {"spreadsheet_id": sid, "anyone": True, "role": "reader"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["anyone"] is True

    _, state = await _run_single_tool_flow(
        f"{unique_id}-se",
        "share_email",
        ["sheets_share"],
        "sheets_share",
        {
            "spreadsheet_id": sid,
            "email": "peer@example.com",
            "role": "writer",
            "anyone": False,
        },
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(state)[0]["email"] == "peer@example.com"

    _, add_state = await _run_single_tool_flow(
        f"{unique_id}-add",
        "add",
        ["sheets_add_sheet"],
        "sheets_add_sheet",
        {"spreadsheet_id": sid, "title": f"Tab-{unique_id}"},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    sheet_id = tool_payloads(add_state)[0]["sheet_id"]
    assert isinstance(sheet_id, int)

    _, rename_state = await _run_single_tool_flow(
        f"{unique_id}-ren",
        "ren",
        ["sheets_rename_sheet"],
        "sheets_rename_sheet",
        {
            "spreadsheet_id": sid,
            "sheet_id": sheet_id,
            "title": f"Renamed-{unique_id}",
        },
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(rename_state)[0]["title"] == f"Renamed-{unique_id}"

    _, delete_state = await _run_single_tool_flow(
        f"{unique_id}-del",
        "del",
        ["sheets_delete_sheet"],
        "sheets_delete_sheet",
        {"spreadsheet_id": sid, "sheet_id": sheet_id},
        mock_llm_with_queue,
        google_api_emulator,
        di=di,
    )
    assert tool_payloads(delete_state)[0]["sheet_id"] == sheet_id
