"""Lara uses the editor client interrupt. No server-side write or model approval flag."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import active_tool_call_context
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from apps.flows.tools.flows.editor_client_tools import (
    flows_editor_propose_interface,
    flows_editor_read_interface,
)
from core.types import JsonObject
from tests.flows.agent_skills_harness import company_scope, make_skill_state

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def editor_state(di: FlowsDi, unique_id: str) -> AsyncIterator[ExecutionState]:
    async with company_scope(f"company_{unique_id}", unique_id, di=di):
        state = make_skill_state(flow_id="lara", unique_id=unique_id)
        state.client_tool_names = [
            flows_editor_read_interface.name,
            flows_editor_propose_interface.name,
        ]
        yield state


async def test_interface_tools_require_an_open_editor(editor_state: ExecutionState) -> None:
    state = editor_state
    state.client_tool_names = []
    args: JsonObject = {"flow_id": "form", "branch_id": "base", "page_id": None, "block_types": []}
    assert "[error]" in str(await flows_editor_read_interface.run(args, state))


async def test_interface_tools_park_read_and_validated_proposal(
    editor_state: ExecutionState,
) -> None:
    state = editor_state
    target: JsonObject = {"flow_id": "form", "branch_id": "design"}
    read: JsonObject = {**target, "page_id": None, "block_types": ["heading"]}
    edit: JsonObject = {
        **target,
        "revision": "revision-from-browser",
        "changes_json": json.dumps(
            [
                {
                    "op": "edit_page",
                    "page_id": "main",
                    "page": {"page_id": "main", "title": "Title"},
                },
                {
                    "op": "insert_block",
                    "page_id": "main",
                    "block": {"type": "heading", "block_id": "a", "text": "Hello"},
                },
            ]
        ),
    }
    for tool, args in [(flows_editor_read_interface, read), (flows_editor_propose_interface, edit)]:
        with active_tool_call_context(
            tool_name=tool.name, tool_call_id="call", node_id="main", state=state
        ):
            with pytest.raises(FlowInterrupt) as parked:
                _ = await tool.run(args, state)
        body = parked.value.body
        assert isinstance(body, ClientToolsInterrupt)
        (spec,) = body.calls
        assert spec.name == tool.name and spec.tool_call_id == "call"
        if tool is flows_editor_read_interface:
            assert spec.arguments == read
        else:
            assert spec.arguments["revision"] == edit["revision"]
            assert "changes_json" not in spec.arguments
            changes = spec.arguments["changes"]
            assert isinstance(changes, list)
            assert changes[0] == {
                "op": "edit_page",
                "page_id": "main",
                "page": {"page_id": "main", "title": "Title"},
            }
            assert isinstance(changes[1], dict) and changes[1]["container"] == "page"


@pytest.mark.parametrize(
    "raw",
    [
        "[]",
        '[{"op":"set_start_page","page_id":"x","approved":true}]',
        '[{"op":"insert_block","page_id":"main","block":{"type":"heading","block_id":"a","level":7}}]',
        '[{"op":"create_page","page":{"page_id":"p","blocks":[{"type":"section","block_id":"x","blocks":[{"type":"text","block_id":"x","markdown":"dup"}]}]}}]',
    ],
)
async def test_invalid_proposals_cannot_open_confirmation(
    raw: str, editor_state: ExecutionState
) -> None:
    result = await flows_editor_propose_interface.run(
        {"flow_id": "form", "branch_id": "base", "revision": "token", "changes_json": raw},
        editor_state,
    )
    assert "[error]" in str(result)
