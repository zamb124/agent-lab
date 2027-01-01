"""Адресация инструментов графа в открытой вкладке редактора."""

from typing import Never

from a2a.helpers.proto_helpers import get_message_text

from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import get_active_tool_call_context
from apps.flows.src.services.flows_client import normalize_flows_branch_id, parse_flow_patch
from apps.flows.src.services.lara_facade import validated_node_patch
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from core.a2a.client_tools import ClientToolCallSpec
from core.i18n import t
from core.types import JsonObject, parse_json_object, require_json_object


def editor_target(
    state: ExecutionState, flow_id: str | None, branch_id: str | None, node_id: str | None = None,
) -> JsonObject | None:
    """У открытого графа один источник. При потере вкладки не переходим на сохранённую версию."""
    variables = state.variables
    if "flows_get_node" not in state.client_tool_names:
        if variables.get("screen") == "flow_editor_node_ai_helper" or (
            variables.get("editor_dirty") is True and variables.get("app_surface") == "flows"
        ):
            raise ValueError("The live editor is unavailable. Reopen this node in Flows.")
        return None
    branch = normalize_flows_branch_id(branch_id)
    active_branch = variables.get("target_branch_id")
    if (
        not flow_id or flow_id != variables.get("flow_id")
        or not isinstance(active_branch, str) or branch != normalize_flows_branch_id(active_branch)
    ):
        raise ValueError("Use the flow and branch currently open in the editor.")
    if node_id and node_id != variables.get("node_id"):
        raise ValueError("Select the requested node in the editor first.")
    return {"flow_id": flow_id, "branch_id": branch, "node_id": node_id}


def request_editor(state: ExecutionState, arguments: JsonObject) -> Never:
    """Продолжение подписанной операции Sandbox через штатную клиентскую волну."""
    call = get_active_tool_call_context()
    if call is None or call.tool_name not in state.client_tool_names:
        raise ValueError("The live editor is unavailable. Reopen this node in Flows.")
    raise FlowInterrupt(body=ClientToolsInterrupt(
        question=t("platform.draft_review.title") if "patch" in arguments else t("flows.interface_editor.review_reading"),
        calls=[ClientToolCallSpec(
            name=call.tool_name, arguments=arguments, node_id=call.node_id, tool_call_id=call.tool_call_id,
        )],
    ))


def _editor_snapshot(state: ExecutionState, target: JsonObject, key: str) -> JsonObject:
    """Ревизия принадлежит ответу вкладки на этом ходу, не аргументам модели."""
    for message in reversed(state.messages):
        if message.task_id != state.task_id or "tool_call_id" not in message.metadata:
            continue
        text = get_message_text(message)
        if not text.startswith("{"):
            continue
        try:
            snapshot = parse_json_object(text, "editor.snapshot")
        except ValueError:
            continue
        if snapshot.get("source") != "editor" or any(snapshot.get(k) != v for k, v in target.items()):
            continue
        revision = snapshot.get(key)
        if isinstance(revision, str) and revision:
            return snapshot
    reader = "flows_get_node" if key == "revision" else "flows_read_context"
    raise ValueError(f"Read this draft with {reader} before proposing changes.")


def propose_editor_patch(state: ExecutionState, target: JsonObject, patch_json: str) -> Never:
    node_id = target["node_id"]
    if not isinstance(node_id, str) or not node_id:
        raise ValueError("Select a node before proposing changes.")
    snapshot = _editor_snapshot(state, target, "revision")
    node = require_json_object(snapshot["node"], "editor.node")
    patch = parse_json_object(patch_json, "flows_patch_node.patch_json")
    if not patch or patch.keys() & {"node_type", "node_id", "headers", "guest_env", "local_variables", "store", "files"}:
        raise ValueError("Propose only editable fields of the current node.")
    if "code" in patch and node.get("node_type") in ("code", "map") and node.get("tool_id") is not None:
        patch["tool_id"] = None
    patch = validated_node_patch(node_id, node, patch)
    request_editor(state, {**target, "revision": snapshot["revision"], "patch": patch})


def propose_agent_patch(state: ExecutionState, target: JsonObject, patch_json: str) -> Never:
    identity = {key: target[key] for key in ("flow_id", "branch_id")}
    snapshot = _editor_snapshot(state, identity, "flow_revision")
    patch = parse_flow_patch(patch_json, editor=True)
    request_editor(state, {**identity, "revision": snapshot["flow_revision"], "patch": patch})
