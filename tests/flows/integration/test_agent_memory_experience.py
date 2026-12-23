# -*- coding: utf-8 -*-
"""Experience-факт end-to-end: успешный ход llm_node пишет fact kind=experience в банк памяти.

Реальный контур: MockLLM + настоящий LlmNodeRunner + durable memory_write активность +
канонический NetworkleClient.create_entity в реальный NETWORKLE. Единственный мок — MockLLM.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI

from apps.flows.src.durable_execution import (
    NodeScheduledPayload,
    SuperstepStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.nodes import LlmNode
from apps.networkle.models.networkle_entity import NetworkleEntity
from core.llm_context import LLMContextPatch
from tests.flows.agent_skills_harness import company_scope, consume_runner, memory_resource
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.durable import persist_runner_state
from tests.flows.fixtures.nodes import configured_node
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


async def test_successful_turn_writes_experience_fact_to_memory_bank(
    app: FastAPI,
    mock_llm_with_queue,
    unique_id: str,
    di,
    networkle_di,
) -> None:
    company_id = "system"
    flow_id = f"exp_flow_{unique_id}"
    namespace = f"exp-mem-{unique_id}"

    async with company_scope(company_id, unique_id, di=di):
        _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
        mock_llm_with_queue(["Готово, ответил на вопрос."])
        node_config = NodeConfig(
            node_id=f"node_{unique_id}",
            node_type=NodeType.LLM_NODE,
            name="Experience runner",
            description="",
            prompt="Answer shortly.",
            tools=[],
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
            llm_context=LLMContextPatch.model_validate(
                {"profile": "standard", "retrieval": {"mode": "off", "rerank": False}}
            ),
            resources={"memory": memory_resource(namespace)},
        )
        state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="расскажи что-нибудь")
        di = await persist_runner_state(app, state)
        await ensure_workflow_started(
            di=di,
            state=state,
            flow_id=flow_id,
            branch_id=state.branch_id,
        )
        node = configured_node(di, LlmNode, node_config)
        runner = await node.get_runner(state)
        placement = runner.memory_capture_placement
        assert placement is not None
        assert placement.stamp["scope"] == "agent"
        assert placement.namespace == namespace

        # канонический durable-контур ноды: ledger-события + attach context (run_node harness)
        superstep_event = await di.workflow_runtime.record_state_event(
            state.session_id,
            state,
            event_type=WorkflowEventType.superstep_started,
            payload=SuperstepStartedPayload(current_nodes=[node.node_id]),
        )
        scheduled_event = await di.workflow_runtime.record_state_event(
            state.session_id,
            state,
            event_type=WorkflowEventType.node_scheduled,
            payload=NodeScheduledPayload(
                node_id=node.node_id,
                node_type="llm_node",
                current_nodes=[node.node_id],
            ),
        )
        state.attach_durable_node_context(
            execution_branch_id=scheduled_event.execution_branch_id,
            node_schedule_sequence=scheduled_event.sequence,
            superstep_sequence=superstep_event.sequence,
        )

        await consume_runner(runner, state, content="расскажи что-нибудь")

    # experience-факт в банке памяти — реальный NETWORKLE, тот же граф, что видит человек
    rows = await NetworkleEntity.objects.filter(namespace=namespace, entity_type="fact").all()
    items = [row.model_dump(mode="json") for row in rows]
    experience = [
        item
        for item in items
        if isinstance(item.get("attributes"), dict) and item["attributes"].get("kind") == "experience"
    ]
    assert len(experience) == 1, f"expected exactly one experience fact, got {len(experience)}: {items}"
    fact = experience[0]
    attrs = fact["attributes"]
    assert attrs.get("source") == "llm_turn_journal"
    assert attrs.get("node_id") == node_config.node_id
    assert isinstance(attrs.get("experience_key"), str) and attrs["experience_key"].startswith("llm-experience:")
    description = fact.get("description")
    assert isinstance(description, str) and "Experience runner" not in description
    assert node_config.node_id in description
