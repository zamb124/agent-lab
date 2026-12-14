"""Unit-тесты diff state для canvas preview."""

from apps.flows.src.runtime.state_diff import (
    build_canvas_result_preview,
    compute_state_diff,
    execution_state_to_diff_json,
    infer_primary_field,
    summarize_canvas_value,
)
from apps.flows.src.state import ExecutionState
from core.types import JsonObject


def test_compute_state_diff_skips_messages() -> None:
    before: JsonObject = {"response": None, "messages": []}
    after: JsonObject = {"response": "hello", "messages": [{"role": "ROLE_USER", "content": "hi"}]}
    items = compute_state_diff(before, after)
    paths = [item.path for item in items]
    assert "response" in paths
    assert "messages" not in paths


def test_compute_state_diff_keeps_all_items() -> None:
    before: JsonObject = {"a": 1, "b": 1, "c": 1}
    after: JsonObject = {"a": 2, "b": 2, "c": 2, "d": 2, "e": 2, "f": 2, "g": 2, "h": 2, "i": 2}
    items = compute_state_diff(before, after)
    assert len(items) > 8
    paths = {item.path for item in items}
    assert paths == {"a", "b", "c", "d", "e", "f", "g", "h", "i"}
    by_path = {item.path: item for item in items}
    assert by_path["i"].change_type == "added"
    assert by_path["i"].value_before is None
    assert by_path["i"].value_after == 2
    assert by_path["a"].change_type == "changed"
    assert by_path["a"].value_before == 1
    assert by_path["a"].value_after == 2


def test_compute_state_diff_keeps_full_new_value() -> None:
    long_text = "X" * 400
    items = compute_state_diff({}, {"response": "ok", "big": long_text})
    by_path = {item.path: item for item in items}
    assert by_path["big"].value_after == long_text
    assert by_path["response"].value_after == "ok"


def test_infer_primary_field_prefers_response() -> None:
    after: JsonObject = {"response": "ok", "result": 1}
    field = infer_primary_field(after, [])
    assert field == "response"


def test_summarize_canvas_value_status_map() -> None:
    text = summarize_canvas_value({"index": {"ok": True, "latency_ms": 14770}})
    assert "index: ok" in text
    assert "14770 ms" in text
    assert "{" not in text


def test_build_canvas_result_preview_mcp() -> None:
    after: JsonObject = {"mcp_result": {"hits": 2}}
    diff_items = compute_state_diff({}, after)
    preview = build_canvas_result_preview("mcp", after, diff_items, "mcp_result")
    assert preview == "1 fields"


def test_build_canvas_result_preview_llm_node() -> None:
    after: JsonObject = {"response": "Hello from LLM"}
    preview = build_canvas_result_preview("llm_node", after, [], "response")
    assert preview == "Hello from LLM"


def test_preview_compares_user_fields_by_json_type_in_stable_order() -> None:
    changes = compute_state_diff(
        {"variables": {"files": 1, "values": [0.0, 1]}, "count": 1, "files": []},
        {"variables": {"values": [-0.0, 1], "files": True}, "count": 1.0, "files": ["hidden"]},
    )
    assert [item.path for item in changes] == ["count", "variables.files", "variables.values"]
    assert all(item.change_type == "changed" for item in changes)


def test_canvas_snapshot_is_detached_and_only_skips_runtime_fields_at_root() -> None:
    state = ExecutionState(
        task_id="task",
        context_id="context",
        user_id="user",
        session_id="flow:context",
        variables={"messages": ["first"], "files": ["a"]},
    )
    before = execution_state_to_diff_json(state)
    assert "messages" not in before and "files" not in before and "task_id" not in before
    messages = state.variables["messages"]
    assert isinstance(messages, list)
    messages.append("second")
    state.response = "done"
    after = execution_state_to_diff_json(state)
    assert before["variables"] == {"messages": ["first"], "files": ["a"]}
    assert compute_state_diff(before, after) == compute_state_diff(before, state.model_dump(mode="json"))
    assert [item.path for item in compute_state_diff(before, after)] == ["response", "variables.messages"]
