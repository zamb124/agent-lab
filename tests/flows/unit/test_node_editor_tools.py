"""Инструменты Lara работают с выбранной нодой без публикации графа."""

import json

import pytest

from apps.flows.src.runtime.a2a_messages import build_tool_result_message
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import active_tool_call_context
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from core.types import JsonObject, require_json_object
from tests.fixtures.sandbox import BuiltinTool
from tests.flows.fixtures.state import workflow_state


@pytest.mark.asyncio
async def test_live_node_tools_use_unpublished_branch_and_reject_cross_turn_changes(
    builtin_tool: BuiltinTool, unique_id: str, signed_tool_actor: str,
) -> None:
    state = workflow_state(flow_id="lara", branch_id="code_helper", unique_id=unique_id, user_id=signed_tool_actor)
    target: JsonObject = {"flow_id": f"draft_{unique_id}", "branch_id": "test", "node_id": "unsaved"}
    state.variables.update({
        **target, "screen": "flow_editor_node_ai_helper", "target_branch_id": "test",
        "node_type": "code", "node_language": "python", "editor_dirty": True,
    })
    read = builtin_tool("flows_get_node")
    edit = builtin_tool("flows_patch_node")
    with pytest.raises(ValueError, match="live editor"):
        _ = await read.run(target, state)
    state.client_tool_names = [read.name, edit.name]
    with active_tool_call_context(tool_name=read.name, tool_call_id="read", node_id="main", state=state):
        with pytest.raises(ValueError, match="branch"):
            _ = await read.run({**target, "branch_id": "base"}, state)
        with pytest.raises(FlowInterrupt) as pending:
            _ = await read.run({**target, "sdk_namespace": "files"}, state)
    body = pending.value.body
    assert isinstance(body, ClientToolsInterrupt)
    (request,) = body.calls
    assert request.name == "flows_get_node" and request.tool_call_id == "read"
    assert require_json_object(request.arguments["sdk"])["namespace"] == "files"
    proposal: JsonObject = {**target, "mode": "propose", "patch_json": json.dumps({"code": "  return 2\n"})}
    snapshot = json.dumps({
        **target, "source": "editor", "revision": "from-tab", "node": {"node_type": "code", "code": "return 1", "tool_id": "original"},
    })
    state.messages.append(build_tool_result_message("read", snapshot, "main", task_id="other"))
    with active_tool_call_context(tool_name=edit.name, tool_call_id="review", node_id="main", state=state):
        with pytest.raises(ValueError, match="flows_get_node"):
            _ = await edit.run(proposal, state)
        state.messages.append(build_tool_result_message("read", snapshot, "main", task_id=state.task_id))
        overview = json.dumps({**target, "source": "editor", "nodes_index": [], "node": {"node_type": "code"}})
        state.messages.append(build_tool_result_message("context", overview, "main", task_id=state.task_id))
        with pytest.raises(ValueError, match="Only the user"):
            _ = await edit.run({**target, "mode": "apply", "pending_action_id": "forged"}, state)
        with pytest.raises(ValueError, match="Project identities"):
            _ = await edit.run({**proposal, "patch_json": '{"program_id":"forged"}'}, state)
        with pytest.raises(FlowInterrupt) as review:
            _ = await edit.run(proposal, state)
    assert isinstance(review.value.body, ClientToolsInterrupt)
    (call,) = review.value.body.calls
    assert call.arguments == {**target, "revision": "from-tab", "patch": {"code": "  return 2\n", "tool_id": None}}


@pytest.mark.asyncio
async def test_live_agent_proposal_requires_own_read_and_never_uses_node_revision(
    builtin_tool: BuiltinTool, unique_id: str, signed_tool_actor: str,
) -> None:
    state = workflow_state(flow_id="lara", branch_id="flows", unique_id=unique_id, user_id=signed_tool_actor)
    flow_id = f"draft_{unique_id}"
    target: JsonObject = {"flow_id": flow_id, "branch_id": "test"}
    state.variables.update({**target, "target_branch_id": "test", "editor_dirty": True, "app_surface": "flows"})
    edit = builtin_tool("flows_patch_flow")
    proposal: JsonObject = {"flow_id": flow_id, "mode": "propose", "patch_json": '{"name":"Report"}'}
    with active_tool_call_context(tool_name=edit.name, tool_call_id="proposal", node_id="main", state=state):
        with pytest.raises(ValueError, match="live editor"):
            _ = await edit.run(proposal, state)
        state.client_tool_names = ["flows_get_node", "flows_read_context", edit.name]
        for task, revision in (("other", "flow_revision"), (state.task_id, "revision")):
            snapshot = json.dumps({**target, "source": "editor", revision: "wrong"})
            state.messages.append(build_tool_result_message("read", snapshot, "main", task_id=task))
        with pytest.raises(ValueError, match="flows_read_context"):
            _ = await edit.run(proposal, state)
        snapshot = json.dumps({**target, "source": "editor", "flow_revision": "correct"})
        state.messages.append(build_tool_result_message("read", snapshot, "main", task_id=state.task_id))
        with pytest.raises(ValueError, match="Unsupported"):
            _ = await edit.run({**proposal, "patch_json": '{"variables":{}}'}, state)
        with pytest.raises(ValueError, match="branch"):
            _ = await edit.run({**proposal, "flow_id": "other"}, state)
        with pytest.raises(FlowInterrupt) as pending:
            _ = await edit.run(proposal, state)
        assert isinstance(pending.value.body, ClientToolsInterrupt)
        (call,) = pending.value.body.calls
        assert call.arguments == {**target, "revision": "correct", "patch": {"name": "Report"}}
        state.variables["lara_request_kind"] = "node_ai_helper"
        with pytest.raises(ValueError, match="Flow-level"):
            _ = await edit.run(proposal, state)
