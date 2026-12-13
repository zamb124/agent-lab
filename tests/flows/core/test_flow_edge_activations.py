"""Переходы видны и в журнале исполнения, и в A2A-артефактах чата."""

import pytest
from a2a.types import TaskArtifactUpdateEvent

from apps.flows.di import FlowsDi
from apps.flows.src.durable_execution import EdgeActivatedPayload
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import ResourceNode
from core.a2a import get_part_data
from core.context import require_active_company
from tests.flows.durable_runtime_harness import run_flow, workflow_state

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles]


@pytest.mark.parametrize(
    ("links", "join"),
    [
        ([("a", "b")], None),
        ([("a", "b"), ("a", "c")], None),
        ([("a", "b"), ("a", "d"), ("b", "c"), ("c", "d")], "d"),
    ],
    ids=["linear", "parallel", "delayed-join"],
)
async def test_edge_activation_order(
    di: FlowsDi, unique_id: str, links: list[tuple[str, str]], join: str | None,
) -> None:
    execution = execution_context_for(di.node_constructor.workflow_runtime)
    nodes = {
        node_id: ResourceNode(
            node_id, {"node_type": "resource", "incoming_policy": "all" if node_id == join else "any"},
            execution=execution, redis_client=di.node_constructor.redis_client,
        )
        for node_id in sorted({node for pair in links for node in pair})
    }
    flow = Flow(
        flow_id=f"edges_{unique_id}", name="Transitions", entry="a", nodes=nodes,
        edges=[{"from_node": source, "to_node": target} for source, target in links],
        interface=default_chat_document(), execution=execution,
        emitter_factory=di.node_constructor.emitter_factory,
    )
    state = workflow_state(flow_id=flow.flow_id, unique_id=unique_id)
    result = await run_flow(di=di, flow=flow, state=state)
    assert result.join_arrived_preds == {}
    expected = [(index, source, target) for index, (source, target) in enumerate(links)]
    events = await A2ATaskProjection.list_events_after_sequence_asc(
        company_id=require_active_company().company_id, task_id=state.task_id, after_sequence=0,
    )
    observed = []
    for item in events:
        event = item.event
        if isinstance(event, TaskArtifactUpdateEvent) and event.artifact.name.startswith("edge_executed_"):
            data = get_part_data(event.artifact.parts[0])
            assert isinstance(data, dict) and data["event"] == "edge_executed"
            observed.append((data["edge_index"], data["from_node"], data["to_node"]))
    assert observed == expected
    history = await di.workflow_runtime.get_state_history(state.session_id)
    recorded = [
        (event.payload.edge_index, event.payload.from_node, event.payload.to_node)
        for event in history.items if isinstance(event.payload, EdgeActivatedPayload)
    ]
    assert recorded == expected
