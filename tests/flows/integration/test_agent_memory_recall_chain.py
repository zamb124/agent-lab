# -*- coding: utf-8 -*-
"""Strict-цепь recall: resolution → compile → recall в CRM → artifact в эмиттере.

Без моков кроме санкционированного MockLLM. Любой разрыв цепи — громкое падение:
(1) memory source обязан попасть в registry из ресурсов агента или узла;
(2) recall обязан дойти до реального CRM и вернуть посеянный fact;
(3) событие memory:recall:* обязано эмититься в A2A-контур задачи.
"""

from __future__ import annotations

from typing import cast

import pytest
from fastapi import FastAPI

from apps.flows.src.durable_execution import (
    NodeScheduledPayload,
    SuperstepStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.models import FlowConfig
from apps.flows.src.models.a2a_projection.task_event import A2ATaskEvent
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.models.resource import ResourceReference
from apps.flows.src.runtime.nodes import LlmNode
from core.config import get_settings
from core.types import JsonObject, require_json_array, require_json_object
from tests.flows.agent_skills_harness import company_scope, make_skill_state
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.integration.test_agent_skills_runtime import (
    _consume_runner,
    _persist_runner_state,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


@pytest.mark.parametrize("on_flow", [False, True], ids=["node", "flow"])
async def test_recall_chain_resolution_compile_crm_artifact(
    on_flow: bool,
    app: FastAPI,
    mock_llm_with_queue,
    unique_id: str,
    di,
    crm_di,
    labor_law_revision: int,
) -> None:
    company_id = "system"
    flow_id = f"recall_flow_{unique_id}"
    namespace = f"recall-mem-{unique_id}"

    fact_name = f"Сверхурочная работа {unique_id}"
    async with company_scope(company_id, unique_id, di=di):
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
        # Посев факта каноничным сервисом — recall обязан найти его по тексту запроса
        await crm_di.entity_service.create_entity(
            entity_type="fact",
            name=fact_name,
            description="Отчётность сдаётся до 5 числа каждого месяца",
            attributes={"kind": "world"},
            namespace=namespace,
        )

        mock_llm_with_queue(["Ответ про регламент."])
        resources = {
            "memory": ResourceReference.model_validate({
                "resource_type": "agent_memory",
                "config": {"namespace": namespace},
            }),
            "memory_aux": ResourceReference.model_validate({
                "resource_type": "agent_memory",
                "config": {"publication_id": "ru-law"},
            }),
        }
        node_config = NodeConfig(
            node_id=f"node_{unique_id}",
            node_type=NodeType.LLM_NODE,
            name="Recall runner",
            description="",
            prompt="Answer shortly.",
            tools=[],
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
            resources={} if on_flow else resources,
        )
        if on_flow:
            await FlowConfig.create_version(FlowConfig(
                flow_id=flow_id,
                name="Recall",
                entry=node_config.node_id,
                nodes={node_config.node_id: {"node_type": "llm_node", "prompt": node_config.prompt}},
                resources=resources,
            ))
        state = make_skill_state(flow_id=flow_id, unique_id=unique_id, content=fact_name)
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
            execution=di.node_constructor.execution_context,
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        runner = await node.get_runner(state)

        # (1) strict: memory source обязан попасть в registry, иначе цепь разорвана на входе
        registry = runner.llm_context_source_registry
        assert registry is not None
        memory_sources = [s for s in registry.sources if s.name.startswith("memory.")]
        # Раздельный recall локального банка и опубликованной редакции.
        assert len(memory_sources) == 2, f"memory source count={len(memory_sources)}, sources={[s.name for s in registry.sources]}"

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

        await _consume_runner(runner, state, content=fact_name)

        rows = await A2ATaskEvent.objects.filter(company_id=company_id, task_id=state.task_id).all()
        recalls: list[JsonObject] = []
        for row in rows:
            artifact = row.event_json.get("artifact")
            if not isinstance(artifact, dict) or not str(artifact.get("name")).startswith("memory:recall:"):
                continue
            parts = require_json_array(artifact["parts"], "recall.parts")
            assert len(parts) == 1
            part = require_json_object(parts[0], "recall.part")
            recalls.append(require_json_object(part["data"], "recall.data"))

        assert len(recalls) == 2
        reference = next(item for item in recalls if item["namespace"] == "publication:ru-law")
        assert reference["namespaces"] == ["publication:ru-law"]
        assert reference["hit_count"]
        assert state.memory_publication_revisions == {"ru-law": labor_law_revision}
        recall = next(item for item in recalls if item["namespace"] == namespace)
        assert recall["namespace"] == namespace
        banks = require_json_array(recall["namespaces"], "recall.namespaces")
        assert banks == [namespace]
        top = require_json_array(recall["top"], "recall.top")
        assert fact_name in [require_json_object(hit, "recall.hit")["name"] for hit in top]
