"""Тесты durable workflow projection для ExecutionState."""

from __future__ import annotations

import uuid

import pytest
from a2a.types import Message
from a2a.types.a2a_pb2 import ROLE_USER

from apps.flows.src.durable_execution import (
    NodeFailedPayload,
    RunStartedPayload,
    SuperstepStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.durable_execution.manager import DurableWorkflowRuntime
from core.a2a import get_part_text, part_has_text
from tests.fixtures.messages import text_message
from tests.flows.fixtures.durable import manual_superstep_payload, user_input_payload
from tests.flows.fixtures.state import workflow_state


@pytest.fixture
def workflow_runtime(app: object, di) -> DurableWorkflowRuntime:
    _ = app
    return di.workflow_runtime


class TestDurableWorkflowProjection:
    @pytest.mark.asyncio
    async def test_get_state_returns_none_for_new_session(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):
        state = await workflow_runtime.get_state(f"new_session:{uuid.uuid4().hex}")
        assert state is None

    @pytest.mark.asyncio
    async def test_save_and_get_projection_with_a2a_messages(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):

        state = workflow_state(flow_id="test_save_get_state", user_id="test-user")
        session_id = state.session_id
        state.messages = [text_message("Hello", ROLE_USER)]
        state.variables = {"key": "value"}

        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.user_input_applied,
            payload=user_input_payload(state),
            snapshot=True,
        )
        loaded = await workflow_runtime.get_state(session_id)

        assert loaded is not None
        assert len(loaded.messages) == 1
        assert isinstance(loaded.messages[0], Message)
        assert loaded.messages[0].role == ROLE_USER
        part = loaded.messages[0].parts[0]
        assert part_has_text(part)
        assert get_part_text(part) == "Hello"
        assert loaded.variables == {"key": "value"}

    @pytest.mark.asyncio
    async def test_history_and_load_state_at_sequence(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):

        state = workflow_state(flow_id="history_flow", user_id="test-user", content="first")
        session_id = state.session_id
        state.variables = {"step": 1}

        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.user_input_applied,
            payload=user_input_payload(state),
            snapshot=True,
        )
        state.content = "second"
        state.variables["step"] = 2
        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.superstep_committed,
            payload=manual_superstep_payload("step-2"),
        )

        history = await workflow_runtime.get_state_history(session_id)
        state_at_first = await workflow_runtime.load_state_at_sequence(session_id, 1)
        state_at_second = await workflow_runtime.load_state_at_sequence(session_id, 2)

        assert history.total == 2
        assert [event.sequence for event in history.items] == [1, 2]
        assert state_at_first is not None
        assert state_at_first.content == "first"
        assert state_at_first.variables == {"step": 1}
        assert state_at_second is not None
        assert state_at_second.content == "second"
        assert state_at_second.variables == {"step": 2}

    @pytest.mark.asyncio
    async def test_fork_rewind_and_manual_patch_are_branch_based(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):

        state = workflow_state(flow_id="time_travel_flow", user_id="test-user", content="first")
        session_id = state.session_id
        state.variables = {"step": 1}

        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.user_input_applied,
            payload=user_input_payload(state),
            snapshot=True,
        )
        state.content = "second"
        state.variables = {"step": 2}
        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.superstep_committed,
            payload=manual_superstep_payload("step-2"),
        )

        fork = await workflow_runtime.fork_state_at_sequence(session_id, 1)
        fork_state = await workflow_runtime.load_state_at_sequence(
            session_id,
            fork.sequence,
            execution_branch_id=fork.execution_branch_id,
        )
        active_before_rewind = await workflow_runtime.get_state(session_id)

        assert fork_state is not None
        assert fork_state.content == "first"
        assert active_before_rewind is not None
        assert active_before_rewind.content == "second"

        rewind = await workflow_runtime.rewind_to_sequence(session_id, 1)
        rewound = await workflow_runtime.get_state(session_id)
        assert rewound is not None
        assert rewound.content == "first"

        patched = rewound.model_copy(deep=True)
        patched.content = "patched"
        patch = await workflow_runtime.patch_state_at_sequence(
            session_id,
            rewind.sequence,
            patched,
        )
        patched_loaded = await workflow_runtime.get_state(session_id)
        branches = await workflow_runtime.list_branches(session_id)

        assert patched_loaded is not None
        assert patched_loaded.content == "patched"
        assert patch.reason.value == "manual_patch"
        assert len(branches) == 4
        assert sum(1 for branch in branches if branch.is_active) == 1

    @pytest.mark.asyncio
    async def test_retry_from_failure_restores_failed_node_boundary(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):

        state = workflow_state(flow_id="retry_flow", user_id="test-user", content="start")
        session_id = state.session_id
        state.current_nodes = ["n1"]

        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.superstep_started,
            payload=SuperstepStartedPayload(current_nodes=["n1"]),
            snapshot=True,
        )
        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.node_failed,
            payload=NodeFailedPayload(
                failed_nodes=["n1"],
                current_nodes=["n1"],
                error="boom",
                recover_sequence=1,
                preserved_node_writes=[],
            ),
        )

        retry = await workflow_runtime.retry_from_failure(session_id)
        retried = await workflow_runtime.get_state(session_id)
        history = await workflow_runtime.get_state_history(session_id)

        assert retry.reason.value == "retry"
        assert retried is not None
        assert retried.current_nodes == ["n1"]
        assert history.items[-1].event_type is WorkflowEventType.retry_scheduled

    @pytest.mark.asyncio
    async def test_projection_rehydrates_after_cache_delete(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):

        state = workflow_state(flow_id="rehydrate_flow", user_id="test-user", content="cached")
        session_id = state.session_id

        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.state_projection_committed,
            snapshot=True,
        )
        assert await workflow_runtime.delete_state(session_id) is True

        loaded = await workflow_runtime.get_state(session_id)
        assert loaded is not None
        assert loaded.content == "cached"

    @pytest.mark.asyncio
    async def test_terminal_event_updates_projection(
        self,
        workflow_runtime: DurableWorkflowRuntime,
    ):

        state = workflow_state(flow_id="terminal_flow", user_id="test-user")
        session_id = state.session_id
        state.response = "done"

        _ = await workflow_runtime.record_state_event(
            session_id,
            state,
            event_type=WorkflowEventType.run_started,
            payload=RunStartedPayload(),
            snapshot=True,
        )
        _ = await workflow_runtime.save_terminal_state(session_id, state, "completed")

        loaded = await workflow_runtime.get_state(session_id)
        history = await workflow_runtime.get_state_history(session_id)

        assert loaded is not None
        assert loaded.terminal_task_state == "completed"
        assert loaded.response == "done"
        assert history.total == 2
        assert history.items[-1].event_type is WorkflowEventType.run_terminal
