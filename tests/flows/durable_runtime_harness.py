from __future__ import annotations

from a2a.helpers.proto_helpers import get_message_text

from apps.flows.di import FlowsDi
from apps.flows.src.contracts import RuntimeFlowProtocol
from apps.flows.src.durable_execution import (
    RunStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.runtime.nodes import BaseNode
from apps.flows.src.state import ExecutionState
from core.a2a.codec import mapping_from_struct


def tool_result_contents(state: ExecutionState) -> dict[str, str]:
    out: dict[str, str] = {}
    for msg in state.messages:
        metadata = mapping_from_struct(msg.metadata) if msg.HasField("metadata") else {}
        tool_call_id = metadata.get("tool_call_id")
        if isinstance(tool_call_id, str):
            assert tool_call_id not in out, f"Повтор результата {tool_call_id}"
            out[tool_call_id] = get_message_text(msg)
    return out


def workflow_state(
    *,
    flow_id: str,
    unique_id: str,
    branch_id: str = "default",
    content: str | None = None,
    **extra: object,
) -> ExecutionState:
    context_id = f"context-{unique_id}"
    payload: dict[str, object] = {
        "task_id": f"task-{unique_id}",
        "context_id": context_id,
        "user_id": f"user-{unique_id}",
        "session_id": f"{flow_id}:{context_id}",
        "branch_id": branch_id,
    }
    if content is not None:
        payload["content"] = content
    payload.update(extra)
    return ExecutionState.model_validate(payload)


async def ensure_workflow_started(
    *,
    di: FlowsDi,
    state: ExecutionState,
    flow_id: str,
    branch_id: str,
) -> None:
    if state.session_flow_id != flow_id:
        raise RuntimeError(
            f"Workflow state session flow {state.session_flow_id!r} does not match {flow_id!r}"
        )
    position = await di.workflow_runtime.get_active_execution_position(state.session_id)
    if position is not None:
        return
    _ = await di.workflow_runtime.record_state_event(
        state.session_id,
        state,
        event_type=WorkflowEventType.run_started,
        payload=RunStartedPayload(
            flow_id=flow_id,
            branch_id=branch_id,
            task_id=state.task_id,
            flow_config_version=state.flow_config_version,
        ),
        snapshot=True,
    )


async def run_flow(
    *,
    di: FlowsDi,
    flow: RuntimeFlowProtocol | None,
    state: ExecutionState,
) -> ExecutionState:
    assert flow is not None
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow.flow_id,
        branch_id=state.branch_id,
    )
    return await flow.run(state)


async def run_node(
    *,
    di: FlowsDi,
    node: BaseNode,
    state: ExecutionState,
) -> ExecutionState:
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
    )
    return await node.run_single(state)
