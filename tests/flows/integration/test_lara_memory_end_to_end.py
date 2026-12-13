# -*- coding: utf-8 -*-
"""End-to-end proof памяти Lara: user1 пишет факт в живом ходе — user2 читает.

Полная цепь на реальной инфраструктуре: копия lara через loader-path → main-нода
без node-level resources → memory резолвится из FLOW-level resources бандла →
успешный ход пишет experience-факт в банк lara-memory → recall от имени второго
пользователя компании видит факт. Единственный мок — MockLLM.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI

from apps.crm.models.api import MemoryRecallRequest
from apps.crm.models.crm_entity import CRMEntity
from apps.flows.src.durable_execution import (
    NodeScheduledPayload,
    SuperstepStartedPayload,
    WorkflowEventType,
)
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.node_config import NodeConfig
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.services.flows_loader import FlowsLoader
from core.config import get_settings
from core.context import clear_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject
from tests.flows.agent_skills_harness import make_skill_state
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.integration.test_agent_skills_runtime import (
    _consume_runner,
    _persist_runner_state,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _ctx(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"e2e_{tag}",
        channel="test",
        metadata={},
    )


async def test_lara_memory_end_to_end_user1_writes_user2_reads(
    app: FastAPI,
    mock_llm_with_queue,
    unique_id: str,
    di,
    crm_di,
) -> None:
    company_id = f"e2eco-{unique_id}"
    user1 = f"e2eu1-{unique_id}"
    user2 = f"e2eu2-{unique_id}"

    company = Company(
        company_id=company_id,
        name=f"Company {company_id}",
        subdomain=f"e2e-{unique_id}",
        owner_user_id=user1,
        members={},
    )
    _ = await Company.set(company)
    for uid, roles in ((user1, ["owner"]), (user2, ["member"])):
        user = User(user_id=uid, name=f"User {uid}")
        _ = await User.set(user)
        _ = await set_company_member_roles(
            authz=di.authz_service, company=company, user=user, roles=roles
        )

    set_context(_ctx(company_id, user1, f"init_{unique_id}"))
    try:
        _ = await crm_di.company_init_service.initialize_company(company_id)
        from apps.flows.src.services.flows_loader import load_tools_to_db

        _ = await load_tools_to_db(
            flow_access_service=di.flow_access_service,
            company_id=company_id,
        )
        from apps.flows.src.services.platform_assistant_skills import seed_platform_assistant_skills

        _ = await seed_platform_assistant_skills(di.files_service, company_id)
        loader = FlowsLoader(
            bundles_dir=Path("apps/flows/bundles"),
            registry_path=Path("apps/flows/registry.yaml"),
            flow_access_service=di.flow_access_service,
            files_service=di.files_service,
            agent_memory_provisioner=di.agent_memory_provisioner,
        )
        _ = await loader._load_flow_bundle("lara")
    finally:
        clear_context()

    # живой ход user1: main-нода lara, memory резолвится из flow-level ресурсов
    set_context(_ctx(company_id, user1, f"u1_{unique_id}"))
    try:
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        assert "memory" in flow.resources, "memory resource потерян в копии lara"
        main_raw = flow.nodes.get("main")
        assert main_raw is not None
        main_payload = dict(main_raw)
        main_payload["node_id"] = "main"
        node_config = NodeConfig.model_validate(main_payload)

        state = make_skill_state(flow_id="lara", unique_id=unique_id, content="запомни: наш главный поставщик Ромашка")
        di = await _persist_runner_state(app, state)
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
        await _consume_runner(runner, state, content="запомни: наш главный поставщик Ромашка")
    finally:
        clear_context()

    # experience-факт записан именно в банк lara-memory компании
    rows = await CRMEntity.objects.filter(namespace="lara-memory", entity_type="fact", company_id=company_id).all()
    items = [row.model_dump(mode="json") for row in rows]
    experience = [
        item
        for item in items
        if isinstance(item.get("attributes"), dict) and item["attributes"].get("kind") == "experience"
    ]
    assert len(experience) == 1, f"experience-факт не записан в lara-memory: {items}"

    # ФИНАЛЬНОЕ ДОКАЗАТЕЛЬСТВО: user2 той же компании — recall видит факт user1
    set_context(_ctx(company_id, user2, f"u2_{unique_id}"))
    try:
        response = await crm_di.entity_service.recall_memory(
            MemoryRecallRequest(namespace="lara-memory", query="поставщик опыт работа", budget="wide", max_tokens=4096)
        )
        names = [item.name for item in response.items]
        assert len(response.items) >= 1, f"user2 не видит память user1 — sharing сломан: {names}"
    finally:
        clear_context()
async def test_lara_interface_exposes_memory_bank_for_chat_brain(
    unique_id: str,
    di,
    crm_di,
) -> None:
    """Банк lara-memory виден в interface-ответе — мозг в шапке чата с первого экрана.

    scan_flow_memory_banks — честный скан конфига копии lara: flow-level ресурс
    с show_in_chat=true обязан давать мозг до первого обращения к памяти.
    """
    from apps.flows.src.services.flow_memory_banks import scan_flow_memory_banks

    company_id = f"ifco-{unique_id}"
    owner_id = f"ifow-{unique_id}"
    company = Company(
        company_id=company_id,
        name=f"Company {company_id}",
        subdomain=f"if-{unique_id}",
        owner_user_id=owner_id,
        members={},
    )
    _ = await Company.set(company)
    owner = User(user_id=owner_id, name=f"User {owner_id}")
    _ = await User.set(owner)
    _ = await set_company_member_roles(
        authz=di.authz_service, company=company, user=owner, roles=["owner"]
    )

    set_context(_ctx(company_id, owner_id, f"if_{unique_id}"))
    try:
        _ = await crm_di.company_init_service.initialize_company(company_id)
        from apps.flows.src.services.flows_loader import load_tools_to_db

        _ = await load_tools_to_db(
            flow_access_service=di.flow_access_service,
            company_id=company_id,
        )
        loader = FlowsLoader(
            bundles_dir=Path("apps/flows/bundles"),
            registry_path=Path("apps/flows/registry.yaml"),
            flow_access_service=di.flow_access_service,
            files_service=di.files_service,
            agent_memory_provisioner=di.agent_memory_provisioner,
        )
        _ = await loader._load_flow_bundle("lara")

        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        banks = await scan_flow_memory_banks(flow, "console")
        namespaces = [bank.namespace for bank in banks]
        assert "lara-memory" in namespaces, (
            f"мозг lara-memory не виден в interface — банки: {namespaces}"
        )
    finally:
        clear_context()
