"""Build independent Flows states with one source of session identity."""

from collections.abc import Mapping
from uuid import uuid4

from apps.flows.src.channels.request_context_variables import flow_variables_from_request_context
from apps.flows.src.runners.capability_context import check_execution_identity
from apps.flows.src.state import ExecutionState
from core.capabilities.models import CapabilityExecutionContext
from core.models.context_models import Context


def workflow_state(
    *,
    flow_id: str = "test-agent",
    unique_id: str | None = None,
    user_id: str | None = None,
    request_context: Context | None = None,
    context_id: str | None = None,
    task_id: str | None = None,
    branch_id: str = "default",
    content: str | None = None,
    state_fields: Mapping[str, object] | None = None,
    **extra: object,
) -> ExecutionState:
    """Derive a single session identity. Only scenario-specific state is extensible."""
    if not flow_id or ":" in flow_id:
        raise ValueError(f"Invalid flow_id: {flow_id!r}")
    if "session_id" in extra:
        raise ValueError("session_id is derived from flow_id and context_id")
    if request_context is not None:
        if user_id is not None:
            raise ValueError("user_id is derived from request_context")
        user_id = request_context.user.user_id
    key = uuid4().hex if unique_id is None else unique_id
    context = f"context-{key}" if context_id is None else context_id
    payload: dict[str, object] = {
        "task_id": f"task-{key}" if task_id is None else task_id,
        "context_id": context,
        "user_id": f"user-{key}" if user_id is None else user_id,
        "session_id": f"{flow_id}:{context}",
        "branch_id": branch_id,
    }
    if state_fields is not None:
        conflicts = state_fields.keys() & (payload.keys() | extra.keys())
        if conflicts or ("content" in state_fields and content is not None):
            raise ValueError(
                f"Overlapping workflow state fields: {sorted(conflicts or {'content'})}"
            )
        payload.update(state_fields)
    payload.update(extra)
    if content is not None:
        payload["content"] = content
    state = ExecutionState.model_validate(payload)
    if request_context is not None:
        state.variables.update(flow_variables_from_request_context(request_context))
    return state


def lara_state(*, unique_id: str, branch_id: str, user_id: str, suffix: str = "") -> ExecutionState:
    case = f"{branch_id}-{unique_id}{suffix}"
    return workflow_state(
        flow_id="lara",
        unique_id=case,
        user_id=user_id,
        branch_id=branch_id,
        content=f"{branch_id} runtime {unique_id}{suffix}",
    )


def capability_state(context: CapabilityExecutionContext) -> ExecutionState:
    """Use the same actor, branch and session as the capability invocation."""
    state = workflow_state(
        flow_id=context.flow_id,
        task_id=context.task_id,
        context_id=context.context_id,
        user_id=context.user_id,
        branch_id=context.branch_id,
    )
    check_execution_identity(state, context)
    return state
