from __future__ import annotations

import pytest
from a2a.helpers.proto_helpers import get_message_text

from apps.flows.di import FlowsDi
from apps.flows.src.contracts import RuntimeFlowProtocol
from apps.flows.src.durable_execution import (
    RunStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.nodes import BaseNode
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import HandoffInterrupt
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


async def start_child_handoff(
    di: FlowsDi, parent: ExecutionState, child_flow_id: str, *, case_id: str
) -> tuple[HandoffInterrupt, ExecutionState]:
    """Передать заявку через зарегистрированный инструмент и создать состояние дочернего Flow."""
    handoff = di.tool_registry.get("handoff_to_flow")
    assert handoff is not None
    with pytest.raises(FlowInterrupt) as raised:
        _ = await handoff.run(
            {
                "target_flow_id": child_flow_id,
                "target_branch_id": "default",
                "variables": {"case_id": case_id},
                "reason": "Нужна специализация",
            },
            parent,
        )
    body = raised.value.body
    assert isinstance(body, HandoffInterrupt)
    orchestrator = di.node_constructor.handoff_orchestrator_service
    request = await orchestrator.validate_handoff_target(body)
    context_id, session_id = orchestrator.build_child_session_ids(parent.context_id, child_flow_id)
    child = await orchestrator.ensure_child_state(
        parent_state=parent,
        body=request,
        child_session_id=session_id,
        child_context_id=context_id,
        child_depth=orchestrator.assert_handoff_depth_allowed(parent),
    )
    assert child.session_id == session_id
    assert child.context_id == context_id
    assert child.variables == {"case_id": case_id}
    return request, child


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
