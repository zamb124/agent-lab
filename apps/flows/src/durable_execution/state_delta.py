"""Результат activity с изменениями проекции. Применяется при replay без повторного вызова."""

from __future__ import annotations

from apps.flows.src.durable_execution.models import (
    ExecutionStateDelta,
    apply_state_delta,
    build_state_delta,
)
from apps.flows.src.state import ExecutionState
from core.types import JsonObject, JsonValue, require_json_object


def capture_activity_result(
    before: ExecutionState, after: ExecutionState, result: JsonValue,
) -> JsonObject:
    delta = build_state_delta(before, after)
    return {
        "result": result,
        "state_delta": require_json_object(delta.model_dump(mode="json"), "activity.state_delta"),
    }


def replay_activity_result(state: ExecutionState, completed: JsonObject) -> JsonValue:
    """Отсутствие результата или дельты означает повреждение записи, даже если результат nullable."""
    if "result" not in completed or "state_delta" not in completed:
        raise ValueError("Stateful activity requires result and state_delta")
    delta = ExecutionStateDelta.model_validate(completed["state_delta"])
    if not delta.is_empty():
        restored = apply_state_delta(state, delta)
        state.merge_from(restored, full_trust=True)
        for key in delta.fields_unset:
            if key not in ExecutionState.model_fields and key in state:
                delattr(state, key)
    return completed["result"]
