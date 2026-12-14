"""PostgreSQL сравнивает попытку при завершении, включая позднюю доставку результата."""

from datetime import timedelta

import pytest

from apps.flows.src.durable_execution import (
    ActivityAttempt,
    SideEffectPolicy,
    WorkflowConcurrencyError,
    WorkflowEventType,
    WorkflowStateEventSpec,
)
from apps.flows.src.state import ExecutionState
from core.context import require_context
from core.utils.time import utcnow

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles]


async def test_expired_attempt_cannot_complete_or_fail_its_successor(di, unique_id: str) -> None:
    runtime = di.workflow_runtime
    state = ExecutionState(
        task_id=f"task-{unique_id}",
        session_id=f"attempts:{unique_id}",
        context_id=unique_id,
        user_id=require_context().user.user_id,
    )
    initial = await runtime.record_state_event(state.session_id, state, snapshot=True)
    activity_id = f"{state.session_id}:node:lookup"

    async def schedule(policy=SideEffectPolicy.idempotent):
        return await runtime.record_activity_scheduled(
            session_id=state.session_id,
            activity_id=activity_id,
            activity_type="lookup",
            input_payload={"key": unique_id},
            node_id="lookup",
            execution_branch_id=initial.execution_branch_id,
            side_effect_policy=policy,
        )

    assert await schedule() is None
    first = await runtime.record_activity_started(activity_id=activity_id)
    assert await ActivityAttempt.objects.filter(activity_attempt_id=first).update(
        using="flows", returning=False, lease_until=utcnow() - timedelta(seconds=1),
    ) == 1
    assert await schedule() is None
    second = await runtime.record_activity_started(activity_id=activity_id)
    assert first != second
    assert not await runtime.record_activity_completed(activity_attempt_id=first, result_json={"late": True})
    assert not await runtime.record_activity_completed(activity_attempt_id=first, error="late failure")
    with pytest.raises(ValueError, match="exactly one"):
        await runtime.record_activity_completed(activity_attempt_id=second)
    with pytest.raises(ValueError, match="exactly one"):
        await runtime.record_activity_completed(activity_attempt_id=second, error="failed", result_json={})
    assert await runtime.record_activity_completed(activity_attempt_id=second, result_json={"value": 42})
    assert not await runtime.record_activity_completed(activity_attempt_id=second, result_json={"value": 0})
    assert await schedule() == {"value": 42}
    with pytest.raises(ValueError, match="idempotency collision"):
        await schedule(SideEffectPolicy.non_idempotent)


async def test_rewound_workflow_does_not_resume_on_old_attempt(di, unique_id: str) -> None:
    runtime = di.workflow_runtime
    state = ExecutionState(
        task_id=f"task-{unique_id}",
        session_id=f"rewind:{unique_id}",
        context_id=unique_id,
        user_id=require_context().user.user_id,
    )
    initial = await runtime.record_state_event(state.session_id, state, snapshot=True)
    activity_id = f"{state.session_id}:node:remote"
    assert await runtime.record_activity_scheduled(
        session_id=state.session_id,
        execution_branch_id=initial.execution_branch_id,
        activity_id=activity_id,
        activity_type="remote_flow",
        input_payload={},
        side_effect_policy=SideEffectPolicy.non_idempotent,
    ) is None
    attempt = await runtime.record_activity_started(activity_id=activity_id)
    branch = await runtime.rewind_to_sequence(state.session_id, initial.sequence)
    assert branch.execution_branch_id != initial.execution_branch_id
    assert not await runtime.record_activity_completed(activity_attempt_id=attempt, result_json={"late": True})
    with pytest.raises(WorkflowConcurrencyError, match="branch changed"):
        await runtime.record_state_events(
            state.session_id,
            [WorkflowStateEventSpec(state=state, event_type=WorkflowEventType.state_projection_committed)],
            execution_branch_id=initial.execution_branch_id,
        )
    position = await runtime.get_active_execution_position(state.session_id)
    assert position.execution_branch_id == branch.execution_branch_id
    assert position.head_sequence == branch.sequence
