# -*- coding: utf-8 -*-
"""Strict-цепь recall: resolution → compile → recall в CRM → artifact в эмиттере.

Без моков кроме санкционированного MockLLM. Любой разрыв цепи — громкое падение:
(1) memory source обязан попасть в registry из inline-ресурсов ноды;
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
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import LlmNode
from core.config import get_settings
from core.types import JsonObject
from tests.flows.agent_skills_harness import company_scope, make_skill_state
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.integration.test_agent_skills_runtime import (
    _consume_runner,
    _persist_runner_state,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


async def test_recall_chain_resolution_compile_crm_artifact(
    app: FastAPI,
    mock_llm_with_queue,
    unique_id: str,
    di,
    crm_di,
) -> None:
    company_id = "system"
    flow_id = f"recall_flow_{unique_id}"
    namespace = f"recall-mem-{unique_id}"

    async with company_scope(company_id, unique_id, di=di):
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
        # Посев факта каноничным сервисом — recall обязан найти его по тексту запроса
        await crm_di.entity_service.create_entity(
            entity_type="fact",
            name="Регламент отчётности",
            description="Отчётность сдаётся до 5 числа каждого месяца",
            attributes={"kind": "world"},
            namespace=namespace,
        )

        mock_llm_with_queue(["Ответ про регламент."])
        node_config = NodeConfig(
            node_id=f"node_{unique_id}",
            node_type=NodeType.LLM_NODE,
            name="Recall runner",
            description="",
            prompt="Answer shortly.",
            tools=[],
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
            resources={
                "memory": {
                    "resource_type": "agent_memory",
                    "config": {"namespace": namespace},
                },
                # второй recall-only банк — мультибанк в живой форме: банки coexist,
                # но recall один логический (capture-банк), оба в namespaces артефакта
                "memory_aux": {
                    "resource_type": "agent_memory",
                    "config": {"namespace": f"{namespace}-aux", "capture_enabled": False},
                },
            },
        )
        state = make_skill_state(flow_id=flow_id, unique_id=unique_id, content="расскажи про регламент отчётности")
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

        # (1) strict: memory source обязан попасть в registry, иначе цепь разорвана на входе
        registry = runner.llm_context_source_registry
        if registry is None:
            # диагностическая декомпозиция разрыва — какой именно гейт сработал
            from apps.flows.src.runtime.agent_memory_resource import resolve_agent_memory_settings_for_runtime
            from apps.flows.src.runtime.nodes import _config_resource_refs

            node_refs = _config_resource_refs(node.config)
            banks_direct = await resolve_agent_memory_settings_for_runtime(
                flow_resources={}, skill_resources=None, node_resources_raw=node_refs
            )
            # плотная декомпозиция: что видит policy-резолв внутри ноды на самом деле
            base_probe = node._create_default_config()
            direct_policy = await node._resolve_effective_llm_context_policy(base_probe, state)
            from apps.flows.src.runtime.llm_context_resource import resolve_llm_context_policy_for_runtime
            manual_policy = await resolve_llm_context_policy_for_runtime(
                llm_context_resource_key=None,
                flow_resources={}, skill_resources=None,
                node_resources_raw=node_refs,
                node=base_probe.llm_context,
            )
            raise AssertionError(
                "registry None; "
                f"runner_policy={runner.llm_context_policy.mode if runner.llm_context_policy else None} "
                f"direct_policy={direct_policy.mode} manual_policy={manual_policy.mode} "
                f"base_llm_context={'yes' if base_probe.llm_context is not None else 'no'} "
                f"node_refs={list(node_refs.keys())} banks_direct={len(banks_direct or [])} "
                f"mem_ns={runner.memory_namespace}"
            )
        assert registry is not None
        memory_sources = [s for s in registry.sources if s.name.startswith("memory.")]
        # один логический recall: CRM recall компани-вайд, веер давал бы идентичные наборы
        assert len(memory_sources) == 1, f"memory source count={len(memory_sources)}, sources={[s.name for s in registry.sources]}"

        # Перехват recall на уровне реального CRM-клиента — доказательство, что recall дошёл
        recall_calls: list[dict] = []
        original_recall = di.node_constructor.crm_client.recall_memory

        async def spy_recall(payload: dict) -> dict:
            recall_calls.append(payload)
            return await original_recall(payload)

        memory_sources[0]._crm_client.recall_memory = spy_recall  # type: ignore[attr-defined]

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

        await _consume_runner(runner, state, content="расскажи про регламент отчётности")

        # (2) strict: recall обязан дойти до CRM с namespace банка
        assert len(recall_calls) >= 1, "recall_memory НЕ дошёл до CRM — цепь разорвана в compile-контуре"
        assert recall_calls[0]["namespace"] == namespace

        # (3) strict: событие memory:recall:* обязано быть в durable A2A-контуре задачи —
        # именно его ловит UI чата в каждом варианте хоста
        from apps.flows.src.models.a2a_projection.task_event import A2ATaskEvent

        # namespace содержит unique_id прогона — фильтр по содержимому артефакта
        # однозначно отделяет события ЭТОГО прогона от residue прошлых в shared-компании
        rows = await A2ATaskEvent.objects.filter(company_id=company_id).all()
        memory_hits = [
            row for row in rows
            if "memory:recall:" in str((row.event_json or {}).get("artifact", {}).get("name", "") or row.event_json)
            and namespace in str(row.event_json)
        ]
        assert len(memory_hits) >= 1, (
            f"memory:recall artifact отсутствует в durable A2A-контуре; rows={len(rows)}"
        )
        # (4) strict: артефакт перечисляет все банки склеенной карты — мозги каждого
        # банка разделяют общий recall, UI не дублирует идентичные чипы
        artifact_parts = (memory_hits[0].event_json or {}).get("artifact", {}).get("parts") or []
        part_data = artifact_parts[0].get("data", {}) if artifact_parts else {}
        # оба банка склеенной карты обязаны присутствовать; чужие банки-копии в shared
        # компании — легитимный результат fan-out recall, а не нарушение цепи
        actual_namespaces = set(part_data.get("namespaces") or [])
        assert {namespace, f"{namespace}-aux"} <= actual_namespaces, (
            f"namespaces в артефакте: {part_data.get('namespaces')}"
        )
