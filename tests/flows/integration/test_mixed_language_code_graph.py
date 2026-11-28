"""Смешанный граф code-нод исполняется реальным run_flow через isolated runners."""

from __future__ import annotations

from typing import cast

import pytest
from fastapi import FastAPI

from apps.flows.di import FlowsDi
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models.flow_config import Edge
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import BaseNode, CodeNode
from apps.flows.src.state import ExecutionState
from tests.flows.durable_runtime_harness import run_flow

pytestmark = pytest.mark.timeout(300)


def _flows_di(app: FastAPI) -> FlowsDi:
    return cast(FlowsDi, cast(object, app.state.di))


def _code_node(app: FastAPI, node_id: str, language: str, code: str) -> CodeNode:
    di = _flows_di(app)
    return CodeNode(
        node_id=node_id,
        config={"node_type": "code", "language": language, "code": code},
        execution=execution_context_for(di.node_constructor.workflow_runtime),
        redis_client=di.node_constructor.redis_client,
    )


@pytest.mark.asyncio
async def test_python_javascript_and_go_nodes_share_state(
    app: FastAPI,
    sandbox_services: dict[str, str],
    unique_id: str,
) -> None:
    _ = sandbox_services
    di = _flows_di(app)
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
        python_id: _code_node(app, python_id, "python", python_code),
        javascript_id: _code_node(app, javascript_id, "javascript", javascript_code),
        go_id: _code_node(app, go_id, "go", go_code),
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
        execution=execution_context_for(di.node_constructor.workflow_runtime),
        emitter_factory=di.node_constructor.emitter_factory,
    )
    state = ExecutionState.model_validate(
        {
            "task_id": f"task_{unique_id}",
            "context_id": f"ctx_{unique_id}",
            "user_id": f"user_{unique_id}",
            "session_id": f"flow_{unique_id}:ctx_{unique_id}",
            "branch_id": "main",
            "messages": [],
            "variables": {},
        }
    )
    completed = await run_flow(di=di, flow=flow, state=state)
    assert completed["pipeline"] == ["python", "javascript", "go"]
