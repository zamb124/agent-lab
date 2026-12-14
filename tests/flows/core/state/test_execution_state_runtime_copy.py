from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.src.state import ExecutionState, NestedStateData


def test_deep_copy_preserves_durable_node_context() -> None:
    state = ExecutionState(
        task_id="task_1",
        context_id="ctx_1",
        user_id="user_1",
        session_id="flow_a:ctx_1",
        content="hi",
    )
    state.attach_durable_node_context(
        execution_branch_id="branch_1",
        node_schedule_sequence=7,
        superstep_sequence=3,
    )

    copied = state.model_copy(deep=True)

    assert copied.durable_execution_branch_id == "branch_1"
    assert copied.durable_node_schedule_sequence == 7
    assert copied.durable_superstep_sequence == 3


@pytest.mark.parametrize(
    "invalid",
    [None, {" ": ["skill"]}, {"node": [" "]}, {"node": ["skill", " skill "]}, {"node": "skill"}],
)
def test_skill_ids_are_strict_in_both_state_types(invalid: object) -> None:
    state = ExecutionState(task_id="task", context_id="ctx", session_id="flow:ctx", user_id="user")
    for model, data in ((ExecutionState, state.model_dump()), (NestedStateData, {})):
        with pytest.raises(ValidationError):
            model.model_validate({**data, "loaded_agent_skill_ids": invalid})


def test_skill_order_survives_projection_restore() -> None:
    skills = {"node": ["second", "first"]}
    state = ExecutionState(task_id="task", context_id="ctx", session_id="flow:ctx", user_id="user")
    state.loaded_agent_skill_ids = skills
    restored = ExecutionState.model_validate_json(state.model_dump_json())
    assert restored.loaded_agent_skill_ids == skills
