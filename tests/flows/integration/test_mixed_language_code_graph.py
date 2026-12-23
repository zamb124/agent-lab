"""Смешанный граф code-нод исполняется реальным run_flow через isolated runners."""

from __future__ import annotations

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models.flow_config import Edge
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import BaseNode
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.code_flow import runtime_code_node
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.timeout(300), pytest.mark.sandbox_vm]


@pytest.mark.asyncio
async def test_python_javascript_and_go_nodes_share_state(
    di: FlowsDi,
    sandbox_services: dict[str, str],
    unique_id: str,
) -> None:
    _ = sandbox_services
    python_id = f"py_{unique_id}"
    javascript_id = f"js_{unique_id}"
    go_id = f"go_{unique_id}"
    python_code = """
async def run(args, state):
    state.pipeline = ['python']
    return {'step': 'python'}
"""
    javascript_code = """
async function run(args, state) {
  const pipeline = Array.isArray(state.pipeline) ? state.pipeline : [];
  pipeline.push('javascript');
  state.pipeline = pipeline;
  return { step: 'javascript' };
}
"""
    go_code = """
package main

func Run(args map[string]any, state map[string]any) (any, error) {
    raw, ok := state["pipeline"].([]any)
    if !ok {
        raw = []any{}
    }
    raw = append(raw, "go")
    state["pipeline"] = raw
    return map[string]any{"pipeline": raw}, nil
}
"""
    nodes: dict[str, BaseNode] = {
        python_id: runtime_code_node(di, python_id, {"language": "python", "code": python_code}),
        javascript_id: runtime_code_node(di, javascript_id, {"language": "javascript", "code": javascript_code}),
        go_id: runtime_code_node(di, go_id, {"language": "go", "code": go_code}),
    }
    flow = Flow(
        flow_id=f"flow_{unique_id}",
        name=f"mixed languages {unique_id}",
        entry=python_id,
        nodes=nodes,
        edges=[
            Edge(from_node=python_id, to_node=javascript_id),
            Edge(from_node=javascript_id, to_node=go_id),
        ],
        interface=default_chat_document(),
        execution=di.node_constructor.execution_context,
        emitter_factory=di.node_constructor.emitter_factory,
    )
    state = workflow_state(flow_id=flow.flow_id, unique_id=unique_id, branch_id="main")
    completed = await run_flow(di=di, flow=flow, state=state)
    assert completed["pipeline"] == ["python", "javascript", "go"]
