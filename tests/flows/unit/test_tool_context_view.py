"""Unit tests for allowlisted ExecutionState projection for code runners."""

from __future__ import annotations

import pytest

from apps.flows.src.runners.tool_context_view import build_tool_context_view
from apps.flows.src.state import ExecutionState
from core.ui_document.protocol import FlowUIAction

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]


def test_ui_action_only_exposes_the_current_turn() -> None:
    state = ExecutionState.create(task_id="task", context_id="ctx", session_id="flow:ctx", user_id="user")
    state.ui_action = FlowUIAction(name="allocate", source="submit", payload={"revision": "first"})
    assert build_tool_context_view(state)["ui_action"] == {
        "name": "allocate", "source": "submit", "payload": {"revision": "first"},
    }
    state.ui_action = None
    assert "ui_action" not in build_tool_context_view(state)


def test_tool_context_view_includes_user_extras() -> None:
    state = ExecutionState.model_validate(
        {
            "task_id": "task-1",
            "context_id": "ctx-1",
            "user_id": "user-1",
            "session_id": "flow:ctx-1",
            "tool_ids": {"python": "cap_python"},
            "secret": "my-secret",
        }
    )
    view = build_tool_context_view(state)
    assert view["tool_ids"] == {"python": "cap_python"}
    assert view["secret"] == "my-secret"
    assert view["messages"] == []
    assert view["tool_results"] == {}
    assert view["ui_slots"] == {}
    assert "flow_timeout_effective_seconds" not in view
    assert "flow_deadline_monotonic" not in view
    assert "node_history" not in view


def test_tool_context_view_accepts_projected_flow_id() -> None:
    state = ExecutionState.model_validate(
        {
            "task_id": "task-1",
            "context_id": "ctx-1",
            "user_id": "user-1",
            "session_id": "flow:ctx-1",
            "flow_id": "flow",
        }
    )
    assert "flow_id" not in state.json_extra()
    view = build_tool_context_view(state)
    assert view["flow_id"] == "flow"
