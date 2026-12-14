from __future__ import annotations

import pytest

from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import BaseNode, CodeNode, NodeInputs, NodeRunResult, create_node
from apps.flows.src.state import ExecutionState


class _PureNode(BaseNode):
    async def _run_impl(self, state: ExecutionState, inputs: NodeInputs) -> NodeRunResult:
        _ = state
        _ = inputs
        return None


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
    execution = di.node_constructor.execution_context
    redis_client = di.redis_client
    flow = Flow(
        flow_id="strict_flow",
        name="Strict",
        entry="n",
        nodes={"n": _PureNode("n", {"node_type": "resource"}, execution=execution, redis_client=redis_client)},
        edges=[],
        interface=default_chat_document(),
        execution=execution,
        emitter_factory=di.node_constructor.emitter_factory,
    )

    with pytest.raises(RuntimeError, match="requires durable workflow instance"):
        _ = await flow.run(_state())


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
