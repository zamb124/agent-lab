"""
Защита системных полей ExecutionState от user code/runtime merge.
"""

from __future__ import annotations

from typing import cast, override

import pytest
from a2a.types import Message, Part, Role
from pydantic import ValidationError

from apps.flows.src.durable_execution.state_delta import (
    capture_activity_result,
    replay_activity_result,
)
from apps.flows.src.flow_ui.runtime import render_conversation
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import BaseNode, NodeInputs, NodeRunResult
from apps.flows.src.runtime.state_merge import merge_parallel_branch
from apps.flows.src.state import (
    ExecutionState,
    assert_frozen_fields_unchanged,
    snapshot_frozen_fields,
)
from apps.flows.src.state.mutation_policy import (
    FIELDS_COPY_FROM_RUNTIME_NODE_STATE,
    FROZEN_STATE_FIELDS,
    USER_TOOL_PARALLEL_STATE_MERGE_FIELDS,
    should_skip_field_on_runtime_node_state_merge,
    user_code_state_mutation_guard,
)
from core.errors import FrozenStateFieldError
from core.files.file_ref import FileRef
from core.types import JsonObject
from core.ui_document.document import FlowUIMarkdownText


def _minimal_state() -> ExecutionState:
    return ExecutionState(
        task_id="task_1",
        context_id="ctx_1",
        user_id="user_1",
        session_id="flow_a:ctx_1",
        content="hi",
    )


def test_user_guard_blocks_frozen_setattr() -> None:
    state = _minimal_state()
    with user_code_state_mutation_guard():
        with pytest.raises(FrozenStateFieldError) as exc:
            state.task_id = "other"
        assert exc.value.payload["field"] == "task_id"


def test_runtime_allows_frozen_setattr() -> None:
    state = _minimal_state()
    state.task_id = "task_2"
    assert state.task_id == "task_2"


def test_snapshot_detects_in_place_mutation() -> None:
    state = _minimal_state()
    state.node_history["n1"] = {"calls": []}
    snap = snapshot_frozen_fields(state)
    calls = cast(list[JsonObject], state.node_history["n1"]["calls"])
    calls.append({"x": 1})
    with pytest.raises(FrozenStateFieldError) as exc:
        assert_frozen_fields_unchanged(state, snap)
    assert exc.value.payload["reason"] == "in_place_mutation"


class _DummyNode(BaseNode):
    @override
    async def _run_impl(self, state: ExecutionState, inputs: NodeInputs) -> NodeRunResult:
        _ = state, inputs
        return None

    def apply_output_mapping_for_test(self, state: ExecutionState, result: JsonObject) -> None:
        self._apply_output_mapping(state, result)


def test_apply_output_mapping_rejects_frozen_key(app, di) -> None:
    _ = app
    node = _DummyNode("n1", config={"node_type": "test_dummy"}, execution=execution_context_for(di.node_constructor.workflow_runtime), redis_client=di.node_constructor.redis_client)  # pyright: ignore[reportArgumentType]
    state = _minimal_state()
    with pytest.raises(FrozenStateFieldError):
        node.apply_output_mapping_for_test(state, {"session_id": "x:y"})


def test_merge_from_preserves_target_identity_when_not_full_trust() -> None:
    tgt = _minimal_state()
    src_dict = tgt.model_dump(exclude_none=False)
    src_dict["task_id"] = "forged"
    src_dict["variables"] = {"k": 1}
    src = ExecutionState.model_validate(src_dict)
    tgt.merge_from(src, full_trust=False)
    assert tgt.task_id == "task_1"
    assert tgt.variables == {"k": 1}


def test_parallel_merge_allowlist_excludes_identity() -> None:
    assert "task_id" not in USER_TOOL_PARALLEL_STATE_MERGE_FIELDS
    assert "flow_deadline_monotonic" not in USER_TOOL_PARALLEL_STATE_MERGE_FIELDS
    assert "variables" in USER_TOOL_PARALLEL_STATE_MERGE_FIELDS


def test_messages_not_in_frozen_set() -> None:
    assert "messages" not in FROZEN_STATE_FIELDS


def test_runtime_node_merge_propagates_handback_terminal_state() -> None:
    assert "terminal_task_state" in FIELDS_COPY_FROM_RUNTIME_NODE_STATE
    assert not should_skip_field_on_runtime_node_state_merge("terminal_task_state")


def test_merge_from_forwards_pending_ui_events() -> None:
    """Очередь ui-событий — PrivateAttr; merge_from переносит её в целевой state и очищает исходный."""
    target = _minimal_state()
    source = target.model_copy(deep=True)
    render = render_conversation(source, [FlowUIMarkdownText(block_id="card", markdown="preview")])
    target.merge_from(source, full_trust=True)
    assert target.drain_ui_events() == [render]
    assert source.drain_ui_events() == []


@pytest.mark.parametrize("from_tool", [True, False])
def test_parallel_branches_do_not_restore_unchanged_keys(from_tool: bool) -> None:
    base = _minimal_state()
    base.variables = {"x": 0, "y": 0, "delete": 1}
    base.tool_results = {"a": 0, "b": 0}
    base.response = "unchanged"
    first_event = render_conversation(base, [FlowUIMarkdownText(block_id="a", markdown="before")])
    merged = base.model_copy(deep=True)
    left, right = base.fork(), base.fork()
    left.variables["x"] = 1
    del left.variables["delete"]
    right.variables["y"] = 2
    left.tool_results["a"] = 1
    right.tool_results["b"] = 2
    left.response = "changed"
    next_event = render_conversation(left, [FlowUIMarkdownText(block_id="b", markdown="after")])
    for index, branch in enumerate((left, right)):
        branch.files.append(FileRef(file_id=str(index), original_name="a", content_type="text/plain", file_size=2))
        merge_parallel_branch(base, branch, merged, from_tool=from_tool)
    assert merged.variables == {"x": 1, "y": 2}
    assert merged.tool_results == {"a": 1, "b": 2}
    assert merged.response == "changed"
    assert [item.file_id for item in merged.files] == ["0", "1"]
    assert merged.drain_ui_events() == [first_event, next_event]
    assert base.variables == {"x": 0, "y": 0, "delete": 1}


def test_typed_messages_survive_snapshot_and_child_fork() -> None:
    parent = _minimal_state()
    message = Message(message_id="msg", role=Role.ROLE_USER, parts=[Part(text="before")])
    parent.messages = [message]
    parent.attach_durable_node_context(execution_branch_id="branch", node_schedule_sequence=7, superstep_sequence=2)
    assert parent.messages[0] is message
    child = parent.fork(child_session=True)
    child.messages[0].parts[0].text = "after"
    assert parent.messages[0].parts[0].text == "before"
    assert child.durable_node_schedule_sequence is None
    assert ExecutionState.model_validate_json(parent.model_dump_json()).messages == [message]
    with pytest.raises(ValidationError):
        parent["messages"] = [None]
    assert parent.messages == [message]


def test_activity_replay_applies_deletions_and_rejects_incomplete_records() -> None:
    state = _minimal_state()
    state["removed"] = "data"
    updated = state.fork()
    del updated.removed
    updated.variables["result"] = 4
    stored = capture_activity_result(state, updated, None)
    for invalid in ({"result": None}, {"state_delta": {}}, {"state_delta": None, "result": "broken"}):
        with pytest.raises(ValueError):
            replay_activity_result(state, invalid)
        assert state.variables == {}
    assert replay_activity_result(state, stored) is None
    assert "removed" not in state
    assert state.variables == {"result": 4}


@pytest.mark.parametrize("from_tool", [True, False])
def test_parallel_merge_uses_journal_value_semantics(from_tool: bool) -> None:
    base = _minimal_state()
    base.variables["flag"] = {"values": [1]}
    base.tool_results["amount"] = 0.0
    base["extra_value"] = {"number": 1}
    base["removed"] = True
    target = base.model_copy(deep=True)
    branch = base.fork()
    branch.variables["flag"] = {"values": [True]}
    branch.tool_results["amount"] = -0.0
    branch["extra_value"] = {"number": 1.0}
    del branch.removed
    merge_parallel_branch(base, branch, target, from_tool=from_tool)
    assert target.variables["flag"]["values"][0] is True
    assert target.tool_results["amount"].hex() == (-0.0).hex()
    assert isinstance(target["extra_value"]["number"], float)
    assert "removed" not in target


def test_parallel_nodes_merge_cursors_and_publication_revisions_per_bank() -> None:
    base = _minimal_state()
    target = base.model_copy(deep=True)
    for key, revision in (("a", 1), ("b", 2)):
        branch = base.fork()
        branch.llm_context_memory_cursor[key] = revision
        branch.memory_publication_revisions[key] = revision
        merge_parallel_branch(base, branch, target, from_tool=False)
    assert target.llm_context_memory_cursor == {"a": 1, "b": 2}
    assert target.memory_publication_revisions == {"a": 1, "b": 2}
