# -*- coding: utf-8 -*-
"""Experience-факт end-to-end: успешный ход llm_node пишет fact kind=experience в банк памяти.

Реальный контур: MockLLM + настоящий LlmNodeRunner + durable memory_write активность +
канонический CrmClient.create_entity в реальный CRM. Единственный мок — MockLLM.
"""

from __future__ import annotations

from typing import cast

import pytest
from fastapi import FastAPI

from apps.crm.models.crm_entity import CRMEntity
from apps.flows.src.durable_execution import (
    NodeScheduledPayload,
    SuperstepStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import LlmNode
from core.config import get_settings
from core.llm_context import LLMContextPatch
from core.types import JsonObject
from tests.flows.agent_skills_harness import company_scope, make_skill_state
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.integration.test_agent_skills_runtime import (
    _consume_runner,
    _persist_runner_state,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


async def test_successful_turn_writes_experience_fact_to_memory_bank(
    app: FastAPI,
    mock_llm_with_queue,
    unique_id: str,
    di,
    crm_di,
) -> None:
    company_id = "system"
    flow_id = f"exp_flow_{unique_id}"
    namespace = f"exp-mem-{unique_id}"

    async with company_scope(company_id, unique_id, di=di):
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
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
            resources={
                "memory": {
                    "resource_type": "agent_memory",
                    "config": {"namespace": namespace},
                }
            },
        )
        state = make_skill_state(flow_id=flow_id, unique_id=unique_id, content="расскажи что-нибудь")
        di = await _persist_runner_state(app, state)
        await ensure_workflow_started(
            di=di,
            state=state,
            flow_id=flow_id,
            branch_id=state.branch_id,
        )
        node = LlmNode(
            node_id=node_config.node_id,
            config=cast(JsonObject, node_config.model_dump(mode="json")),
            node_config=node_config,
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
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

        await _consume_runner(runner, state, content="расскажи что-нибудь")

    # experience-факт в банке памяти — реальный CRM, тот же граф, что видит человек
    rows = await CRMEntity.objects.filter(namespace=namespace, entity_type="fact").all()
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
