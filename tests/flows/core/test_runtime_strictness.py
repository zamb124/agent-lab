from __future__ import annotations

import pytest

from apps.flows.src.durable_execution import NodeFailedPayload, WorkflowEventType
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import BaseNode, CodeNode, NodeInputs, NodeRunResult, create_node
from apps.flows.src.state import ExecutionState
from tests.flows.durable_runtime_harness import run_flow, workflow_state


class _PureNode(BaseNode):
    async def _run_impl(self, state: ExecutionState, inputs: NodeInputs) -> NodeRunResult:
        _ = state
        _ = inputs
        return None


class _TimeoutNode(BaseNode):
    async def _run_impl(self, state: ExecutionState, inputs: NodeInputs) -> NodeRunResult:
        raise TimeoutError()


def _state() -> ExecutionState:
    return ExecutionState(
        task_id="task",
        context_id="ctx",
        user_id="user",
        session_id="strict_flow:ctx",
    )


@pytest.mark.asyncio
async def test_flow_from_config_requires_node_constructor() -> None:
    with pytest.raises(TypeError, match="node_constructor"):
        _ = await Flow.from_config(
            {
                "flow_id": "strict_flow",
                "name": "Strict",
                "entry": "n",
                "nodes": {"n": {"node_type": "resource"}},
                "edges": [{"from_node": "n", "to_node": None}],
            }
        )


@pytest.mark.asyncio
async def test_create_node_requires_node_constructor() -> None:
    with pytest.raises(TypeError, match="node_constructor"):
        _ = await create_node("n", {"node_type": "resource"})


def test_side_effect_node_constructor_requires_execution() -> None:
    with pytest.raises(TypeError, match="execution"):
        _ = CodeNode("code", config={"node_type": "code", "code": "def execute(args, state): pass"})


@pytest.mark.asyncio
async def test_flow_run_requires_existing_workflow_instance(di) -> None:
    with pytest.raises(RuntimeError, match="requires durable workflow instance"):
        _ = await _flow(di, _PureNode).run(_state())


@pytest.mark.asyncio
async def test_failure_without_message_is_recorded(di, unique_id: str) -> None:
    state = workflow_state(flow_id="strict_flow", unique_id=unique_id)
    with pytest.raises(TimeoutError):
        _ = await run_flow(di=di, flow=_flow(di, _TimeoutNode), state=state)
    history = await di.workflow_runtime.get_state_history(state.session_id, limit=100, offset=0)
    [failure] = [event.payload for event in history.items if event.event_type == WorkflowEventType.node_failed]
    assert isinstance(failure, NodeFailedPayload)
    assert failure.failed_nodes == ["n"] and failure.error == "TimeoutError"


def _flow(di, node: type[BaseNode]) -> Flow:
    execution = di.node_constructor.execution_context
    redis_client = di.redis_client
    return Flow(
        flow_id="strict_flow",
        name="Strict",
        entry="n",
        nodes={"n": node("n", {"node_type": "resource"}, execution=execution, redis_client=redis_client)},
        edges=[],
        interface=default_chat_document(),
        execution=execution,
        emitter_factory=di.node_constructor.emitter_factory,
    )


@pytest.mark.asyncio
async def test_side_effect_node_run_requires_existing_workflow_instance(di) -> None:
    node = CodeNode(
        "code",
        config={"node_type": "code", "code": "def execute(args, state): return {}"},
        execution=di.node_constructor.execution_context,
        redis_client=di.redis_client,
    )

    with pytest.raises(RuntimeError, match="requires durable workflow instance"):
        _ = await node.execute(_state())
