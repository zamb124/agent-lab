# -*- coding: utf-8 -*-
"""End-to-end proof памяти Lara: user1 пишет факт в живом ходе — user2 читает.

Полная цепь на реальной инфраструктуре: копия lara через loader-path → main-нода
без node-level resources → memory резолвится из FLOW-level resources бандла →
успешный ход пишет experience-факт в банк lara-memory → recall от имени второго
пользователя компании видит факт. Единственный мок — MockLLM.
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
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.node_config import NodeConfig
from apps.flows.src.runtime.nodes import LlmNode
from apps.networkle.models.api import MemoryRecallRequest
from apps.networkle.models.networkle_entity import NetworkleEntity
from core.config import get_settings
from core.types import JsonObject
from tests.fixtures.auth import Principal, seed_principal
from tests.flows.agent_skills_harness import consume_runner
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.durable import persist_runner_state
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


async def test_lara_memory_end_to_end_user1_writes_user2_reads(
    app: FastAPI,
    mock_llm_with_queue,
    unique_id: str,
    frontend_di,
    lara_owner: Principal,
    di,
    networkle_di,
) -> None:
    from apps.flows.src.services.platform_assistant_skills import seed_platform_assistant_skills

    company_id = lara_owner.company_id
    reader = await seed_principal(
        frontend_di, company_id=company_id, unique_id=f"reader-{unique_id}", roles=["member"],
    )
    async with lara_owner.context():
        _ = await seed_platform_assistant_skills(di.files_service, company_id)
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        assert "memory" in flow.resources, "memory resource потерян в копии lara"
        assert flow.nodes is not None
        main_raw = flow.nodes.get("main")
        assert main_raw is not None
        main_payload = dict(main_raw)
        main_payload["node_id"] = "main"
        node_config = NodeConfig.model_validate(main_payload)

        state = workflow_state(
            flow_id="lara", unique_id=unique_id, content="запомни: наш главный поставщик Ромашка"
        )
        di = await persist_runner_state(app, state)
        await ensure_workflow_started(
            di=di,
            state=state,
            flow_id="lara",
            branch_id=state.branch_id,
        )
        node = LlmNode(
            node_id=node_config.node_id,
            config=cast(JsonObject, node_config.model_dump(mode="json")),
            node_config=node_config,
            execution=di.node_constructor.execution_context,
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            networkle_client=di.node_constructor.networkle_client,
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
        # КЛЮЧЕВОЕ ДОКАЗАТЕЛЬСТВО wiring: у main-ноды нет node-level memory,
        # банк резолвится из flow-level resources копии lara
        placement = runner.memory_capture_placement
        assert placement is not None
        assert placement.stamp["scope"] == "agent"
        assert placement.namespace == "lara-memory", (
            f"memory не резолвится из flow-level ресурсов lara: {placement.namespace}"
        )

        mock_llm_with_queue(["Запомнил: главный поставщик — Ромашка."])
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
        await consume_runner(runner, state, content="запомни: наш главный поставщик Ромашка")

    # experience-факт записан именно в банк lara-memory компании
    rows = await NetworkleEntity.objects.filter(namespace="lara-memory", entity_type="fact", company_id=company_id).all()
    items = [row.model_dump(mode="json") for row in rows]
    experience = [
        item
        for item in items
        if isinstance(item.get("attributes"), dict) and item["attributes"].get("kind") == "experience"
    ]
    assert len(experience) == 1, f"experience-факт не записан в lara-memory: {items}"

    # ФИНАЛЬНОЕ ДОКАЗАТЕЛЬСТВО: user2 той же компании — recall видит факт user1
    async with reader.context():
        response = await networkle_di.entity_service.recall_memory(
            MemoryRecallRequest(namespace="lara-memory", query="поставщик опыт работа", budget="wide", max_tokens=4096)
        )
        names = [item.name for item in response.items]
        assert len(response.items) >= 1, f"user2 не видит память user1 — sharing сломан: {names}"


async def test_lara_interface_exposes_memory_bank_for_chat_brain(lara_owner: Principal) -> None:
    """Банк lara-memory виден в interface-ответе — мозг в шапке чата с первого экрана.

    scan_flow_memory_banks — честный скан конфига копии lara: flow-level ресурс
    с show_in_chat=true обязан давать мозг до первого обращения к памяти.
    """
    from apps.flows.src.services.flow_memory_banks import scan_flow_memory_banks

    async with lara_owner.context():
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        banks = await scan_flow_memory_banks(flow, "console")
        namespaces = [bank.namespace for bank in banks]
        assert "lara-memory" in namespaces, (
            f"мозг lara-memory не виден в interface — банки: {namespaces}"
        )
