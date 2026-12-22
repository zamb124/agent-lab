"""Поля хода ExecutionState (llm_selection, device_name): ledger-delta и политика мутации."""

from __future__ import annotations

import pytest

from apps.flows.src.durable_execution import apply_state_delta, build_state_delta
from apps.flows.src.state.mutation_policy import user_code_state_mutation_guard
from core.ai.requirements import LLMSelection
from core.errors import FrozenStateFieldError
from tests.flows.fixtures.state import workflow_state


def test_turn_fields_survive_ledger_delta_roundtrip() -> None:
    """Reducer восстанавливает выбор хода типизированным и снимает его ходом без ключей."""
    before = workflow_state()
    turn = before.model_copy(deep=True)
    turn.llm_selection = LLMSelection(provider="custom:corp", model="corp-chat")
    turn.device_name = "ide-1"
    turn.workspace_revision = "unbound"

    restored = apply_state_delta(before, build_state_delta(before, turn))

    assert (restored.llm_selection, restored.device_name) == (
        LLMSelection(provider="custom:corp", model="corp-chat"),
        "ide-1",
    )

    assert restored.workspace_revision == "unbound"
    next_turn = restored.model_copy(deep=True)
    next_turn.workspace_revision = None
    next_turn.llm_selection = None
    next_turn.device_name = None
    cleared = apply_state_delta(restored, build_state_delta(restored, next_turn))

    assert cleared.workspace_revision is None
    assert (cleared.llm_selection, cleared.device_name) == (None, None)


def test_turn_selection_assigned_as_json_is_typed() -> None:
    """Копия проекции присваивает JSON-форму: state хранит LLMSelection, а не dict."""
    state = workflow_state()
    state["llm_selection"] = {"provider": "custom:corp", "model": "corp-chat"}

    assert state.llm_selection == LLMSelection(provider="custom:corp", model="corp-chat")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("llm_selection", LLMSelection(provider="custom:corp", model="corp-chat")),
        ("device_name", "intruder"),
        ("workspace_revision", "unbound"),
    ],
)
def test_user_code_cannot_assign_turn_fields(field: str, value: LLMSelection | str) -> None:
    state = workflow_state()
    with user_code_state_mutation_guard():
        with pytest.raises(FrozenStateFieldError):
            state[field] = value
