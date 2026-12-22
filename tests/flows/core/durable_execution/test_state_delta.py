from apps.flows.src.durable_execution import apply_state_delta, build_state_delta
from apps.flows.src.state import ExecutionState
from tests.flows.fixtures.state import workflow_state


def _delta_snapshot(**changes: object) -> ExecutionState:
    # Both sides must describe the same session with nonempty maps to test deletion.
    fields: dict[str, object] = {
        "content": "hello",
        "variables": {"a": 1},
        "tool_results": {"t1": {"ok": True}},
    }
    fields.update(changes)
    return workflow_state(unique_id="delta", state_fields=fields)


def test_state_delta_roundtrip_from_empty() -> None:
    state = _delta_snapshot(response="ok", current_nodes=["n1"])

    delta = build_state_delta(None, state)
    restored = apply_state_delta(None, delta)

    assert restored.model_dump(mode="json", exclude_none=False) == state.model_dump(
        mode="json",
        exclude_none=False,
    )


def test_state_delta_roundtrip_incremental_map_and_fields() -> None:
    before = _delta_snapshot(variables={"a": 1, "remove_me": True}, current_nodes=["n1"])
    after = _delta_snapshot(
        variables={"a": 2, "b": 3},
        tool_results={},
        current_nodes=["n2"],
        response="done",
    )

    delta = build_state_delta(before, after)
    restored = apply_state_delta(before, delta)

    assert delta.variables_set == {"a": 2, "b": 3}
    assert delta.variables_delete == ["remove_me"]
    assert delta.tool_results_delete == ["t1"]
    assert restored.model_dump(mode="json", exclude_none=False) == after.model_dump(
        mode="json",
        exclude_none=False,
    )


def test_state_delta_preserves_json_string_whitespace() -> None:
    before = _delta_snapshot(raw_input="apple, banana, cherry")
    after = _delta_snapshot(
        raw_input="apple, banana, cherry",
        extracted_data={"items": ["apple", " banana", " cherry"], "count": 3},
    )

    delta = build_state_delta(before, after)
    restored = apply_state_delta(before, delta)

    assert delta.fields_set["extracted_data"] == {
        "items": ["apple", " banana", " cherry"],
        "count": 3,
    }
    assert restored.model_dump(mode="json", exclude_none=False) == after.model_dump(
        mode="json",
        exclude_none=False,
    )


def test_state_delta_preserves_extra_field_set_to_null() -> None:
    before = _delta_snapshot(to_remove="value", keep="value")
    after = _delta_snapshot(to_remove=None, keep="value")

    delta = build_state_delta(before, after)
    restored = apply_state_delta(before, delta)

    assert delta.fields_set["to_remove"] is None
    assert "to_remove" not in delta.fields_unset
    assert restored.model_dump(mode="json", exclude_none=False) == after.model_dump(
        mode="json",
        exclude_none=False,
    )


def _dump(state: ExecutionState) -> dict[str, object]:
    return state.model_dump(mode="json", exclude_none=False)


def _message(message_id: str, role: str, text: str) -> dict[str, object]:
    return {"messageId": message_id, "role": role, "parts": [{"text": text}]}


def test_state_delta_appends_messages_when_history_grows() -> None:
    before = _delta_snapshot(messages=[_message("m1", "ROLE_USER", "hi")])
    after = _delta_snapshot(
        messages=[_message("m1", "ROLE_USER", "hi"), _message("m2", "ROLE_AGENT", "hello")],
    )

    delta = build_state_delta(before, after)

    assert len(delta.messages_append) == 1
    assert "messages" not in delta.fields_set
    assert _dump(apply_state_delta(before, delta)) == _dump(after)


def test_state_delta_rewrites_messages_when_history_is_not_a_prefix() -> None:
    before = _delta_snapshot(messages=[_message("m1", "ROLE_USER", "hi"), _message("m2", "ROLE_AGENT", "a")])
    after = _delta_snapshot(messages=[_message("m3", "ROLE_USER", "compacted")])

    delta = build_state_delta(before, after)

    assert delta.messages_append == []
    assert isinstance(delta.fields_set["messages"], list)
    assert _dump(apply_state_delta(before, delta)) == _dump(after)


def test_state_delta_unsets_declared_field_and_drops_removed_extra_field() -> None:
    before = _delta_snapshot(response="done", extra_field="x")
    after_data = _dump(_delta_snapshot(response="done", extra_field="x"))
    after_data["response"] = None
    del after_data["extra_field"]
    after = ExecutionState.model_validate(after_data)

    delta = build_state_delta(before, after)

    assert "response" in delta.fields_unset
    assert "extra_field" in delta.fields_unset
    assert "response" not in delta.fields_set
    restored = apply_state_delta(before, delta)
    assert restored.response is None
    assert "extra_field" not in _dump(restored)
    assert _dump(restored) == _dump(after)


def test_state_delta_carries_flow_ui_slots_and_action() -> None:
    before = _delta_snapshot()
    after = _delta_snapshot(
        ui_action={"name": "submit", "source": "send", "payload": {"draft_id": "d1"}},
        ui_slots={
            "summary": [
                {"type": "metric", "block_id": "total", "label": "Total", "value": "{total}"},
                {
                    "type": "section",
                    "block_id": "s",
                    "blocks": [{"type": "divider", "block_id": "d"}],
                },
            ]
        },
        nested_states={"child": {"content": "x"}},
    )

    delta = build_state_delta(before, after)
    restored = apply_state_delta(before, delta)

    assert set(delta.fields_set) >= {"ui_action", "ui_slots"}
    assert list(delta.nested_states_set) == ["child"]
    assert [block.block_id for block in restored.ui_slots["summary"]] == ["total", "s"]
    assert restored.ui_action is not None and restored.ui_action.name == "submit"
    assert _dump(restored) == _dump(after)

    cleared = build_state_delta(after, _delta_snapshot(nested_states={}))
    assert "ui_action" in cleared.fields_unset
    assert cleared.fields_set["ui_slots"] == {}
    assert cleared.nested_states_delete == ["child"]
    assert _dump(apply_state_delta(after, cleared)) == _dump(_delta_snapshot(nested_states={}))


def test_state_delta_from_empty_carries_messages_and_maps() -> None:
    state = _delta_snapshot(
        messages=[_message("m1", "ROLE_USER", "hi")],
        nested_states={"n": {"content": "x"}},
    )

    delta = build_state_delta(None, state)

    assert len(delta.messages_append) == 1
    assert list(delta.nested_states_set) == ["n"]
    assert "messages" not in delta.fields_set
    assert _dump(apply_state_delta(None, delta)) == _dump(state)


def test_delta_preserves_json_types_in_maps_messages_and_fields() -> None:
    from apps.flows.src.durable_execution.hashing import hash_state_json, projection_json

    before = _delta_snapshot(
        variables={"score": 1, "flags": [False, True]},
        messages=[{**_message("m", "ROLE_USER", "choice"), "metadata": {"selected": True}}],
        data={"value": -0.0},
    )
    after = _delta_snapshot(
        variables={"score": 1.0, "flags": [0, 1]},
        messages=[{**_message("m", "ROLE_USER", "choice"), "metadata": {"selected": 1}}],
        data={"value": 0.0},
        extra_nullable=None,
    )
    restored = apply_state_delta(before, build_state_delta(before, after))
    assert hash_state_json(projection_json(restored)) == hash_state_json(projection_json(after))


def test_workspace_revision_is_absent_until_bound_and_clears_on_next_turn() -> None:
    from apps.flows.src.durable_execution.hashing import projection_json

    initial = _delta_snapshot()
    snapshot = projection_json(initial)
    assert "workspace_revision" not in snapshot
    restored = ExecutionState.model_validate(snapshot)
    assert projection_json(restored) == snapshot

    turn = _delta_snapshot(workspace_revision="unbound")
    bound = apply_state_delta(restored, build_state_delta(restored, turn))
    assert projection_json(bound)["workspace_revision"] == "unbound"
    assert projection_json(apply_state_delta(bound, build_state_delta(bound, initial))) == snapshot
