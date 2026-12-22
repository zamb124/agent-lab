"""Factory contract shared by UI, integrations and isolated state tests."""

import pytest

from tests.flows.fixtures.state import lara_state, workflow_state


def test_state_derives_session_and_isolates_mutable_fields() -> None:
    first = workflow_state(flow_id="review", unique_id="case", user_id="owner")
    second = workflow_state(flow_id="review", unique_id="case", user_id="owner")
    assert first.session_id == second.session_id == "review:context-case"
    assert first.task_id == "task-case"
    assert first.user_id == "owner"
    first.variables["first"] = True
    assert "first" not in second.variables
    assert workflow_state().session_id != workflow_state().session_id


def test_state_rejects_overrides_and_ambiguous_identity() -> None:
    with pytest.raises(ValueError, match="session_id"):
        workflow_state(session_id="another:session")
    with pytest.raises(ValueError, match="flow_id"):
        workflow_state(flow_id="bad:flow")
    with pytest.raises(ValueError, match="task_id"):
        workflow_state(state_fields={"task_id": "override"})
    with pytest.raises(ValueError, match="content"):
        workflow_state(content="first", state_fields={"content": "second"})
    with pytest.raises(ValueError, match="variables"):
        workflow_state(variables={}, state_fields={"variables": {}})


def test_lara_branch_and_case_are_part_of_the_session() -> None:
    first = lara_state(unique_id="case", branch_id="wiki", user_id="member")
    second = lara_state(unique_id="case", branch_id="sync", user_id="member")
    third = lara_state(unique_id="case", branch_id="wiki", user_id="member", suffix="-2")
    assert {state.session_flow_id for state in (first, second, third)} == {"lara"}
    assert len({state.session_id for state in (first, second, third)}) == 3
