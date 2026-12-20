"""Durable-исполнение flow: checkpoint, activity и code runner."""

from __future__ import annotations

from apps.flows.src.durable_execution import DurableWorkflowRuntime, SideEffectPolicy
from apps.flows.src.runners.remote import RemoteSandboxRunner
from apps.flows.src.state import ExecutionState
from core.types import JsonObject


def _condition_result(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("Code condition must return a boolean")
    return value


class FlowExecutionContext:
    """Checkpoint state flow. Не отдаёт Redis, Authz и Files."""

    def __init__(
        self,
        workflow_runtime: DurableWorkflowRuntime,
        sandbox_runner: RemoteSandboxRunner,
    ) -> None:
        self.workflow_runtime: DurableWorkflowRuntime = workflow_runtime
        self.sandbox_runner: RemoteSandboxRunner = sandbox_runner

    async def execute_code_condition(
        self,
        *,
        activity_id: str,
        from_node: str | None,
        input_payload: JsonObject,
        program_id: str,
        language: str,
        state: ExecutionState,
    ) -> bool:
        completed = await self.workflow_runtime.record_activity_scheduled(
            session_id=state.session_id,
            activity_id=activity_id,
            activity_type="code_condition",
            input_payload=input_payload,
            node_id=from_node,
            execution_branch_id=state.durable_edge_execution_branch_id,
            side_effect_policy=SideEffectPolicy.idempotent,
        )
        if completed is not None:
            return _condition_result(completed.get("result"))

        attempt_id = await self.workflow_runtime.record_activity_started(activity_id=activity_id)

        condition_state = state.model_copy(deep=True)
        try:
            executed = await self.sandbox_runner.execute(
                program_id, {}, condition_state, language=language
            )
            condition_result = _condition_result(executed)
        except Exception as exc:
            completed_failed = await self.workflow_runtime.record_activity_completed(
                activity_attempt_id=attempt_id, error=str(exc),
            )
            if not completed_failed:
                raise RuntimeError(
                    f"Failed to mark code condition activity as failed: {activity_id!r}"
                ) from exc
            raise ValueError(
                f"Edge code condition: execution error language={language!r}: {exc}"
            ) from exc
        completed_ok = await self.workflow_runtime.record_activity_completed(
            activity_attempt_id=attempt_id,
            result_json={"result": condition_result},
        )
        if not completed_ok:
            raise RuntimeError(
                f"Failed to mark code condition activity as completed: {activity_id!r}"
            )
        return condition_result
