"""loaded_agent_skill_ids остаётся у своего state и не переезжает в чужой."""

from apps.flows.src.state.execution_state import ExecutionState
from apps.flows.src.state.interrupt_manager import InterruptManager
from apps.flows.src.state.mutation_policy import should_skip_field_on_user_returned_state_copy


def test_nested_llm_keeps_loaded_skills_and_child_copy_does_not() -> None:
    parent = ExecutionState(
        task_id="task",
        context_id="ctx",
        user_id="user",
        session_id="flow:ctx",
    )
    nested = ExecutionState(
        task_id="task",
        context_id="ctx",
        user_id="user",
        session_id="flow:ctx",
        loaded_agent_skill_ids={"sub": ["work-tracking"]},
    )
    InterruptManager.save_nested_state(parent, "sub", nested)
    restored = InterruptManager.load_nested_state(parent, "sub")
    assert restored.loaded_agent_skill_ids == {"sub": ["work-tracking"]}
    assert parent.loaded_agent_skill_ids == {}
    assert should_skip_field_on_user_returned_state_copy("loaded_agent_skill_ids") is True
