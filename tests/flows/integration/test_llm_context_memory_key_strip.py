# -*- coding: utf-8 -*-
"""Strict-тесты llm_context_memory_key_strip: strip мёртвого memory-ключа.

Доказывает на реальной инфраструктуре:
- memory вырезан из company metadata, ResourceDefinition и FlowConfig (nodes+branches)
- остальные поля каждой поверхности нетронуты
- вырезанный конфиг принимает строгая LLMContextPatch (интеграционное доказательство)
- повторный прогон — no-op, версии не плодятся
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.resource import ResourceDefinition, ResourceType
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from apps.flows.src.tasks.llm_context_memory_key_strip_tasks import llm_context_memory_key_strip
from core.context import clear_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.llm_context.models import LLMContextPatch
from core.models.context_models import Context
from core.models.identity_models import Company, User

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _ctx(company_id: str, tag: str, user_id: str = "system") -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}", groups=["admin"]),
        active_company=Company(company_id=company_id, name=company_id, subdomain=""),
        session_id=f"strip_{tag}",
        channel="test",
        metadata={},
    )


async def _seed_company_with_rogue_keys(di, crm_di, company_id: str, unique_id: str) -> dict:
    """Компания с копией lara + memory-ключи, инъектированные во все поверхности."""
    owner_id = f"owner_{unique_id}"
    company = Company(
        company_id=company_id,
        name=f"Company {company_id}",
        subdomain=f"strip-{unique_id}",
        owner_user_id=owner_id,
        members={},
        metadata={
            "ai_providers": {
                "llm_context": {
                    "memory": "session",
                    "profile": "standard",
                    "retrieval": {"mode": "hybrid"},
                }
            }
        },
    )
    _ = await Company.set(company)
    owner = User(user_id=owner_id, name=f"User {owner_id}")
    _ = await User.set(owner)
    _ = await set_company_member_roles(
        authz=di.authz_service, company=company, user=owner, roles=["owner"]
    )

    set_context(_ctx(company_id, f"seed_{unique_id}", user_id=owner_id))
    try:
        _ = await crm_di.company_init_service.initialize_company(company_id)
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

        # инъекция rogue-ключей в копию lara: nodes + branches.
        # create_version валидирует GraphNodeConfig строго и ключ отвергнет —
        # это и есть доказательство ловушки. Реальные rogue-данные могли
        # появиться только в эпоху до валидации — симулируем прямой записью
        # через save(), минуя write-path валидацию.
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        assert flow.nodes is not None
        node_ids = list(flow.nodes.keys())
        assert len(node_ids) > 0
        first_node = flow.nodes[node_ids[0]]
        assert isinstance(first_node, dict)
        first_node["llm_context"] = {"memory": "flow", "profile": "compact"}
        branch_ids = list(flow.branches.keys())
        assert len(branch_ids) > 0
        branch = flow.branches[branch_ids[0]]
        assert branch.nodes
        branch_node_ids = list(branch.nodes.keys())
        branch_node = branch.nodes[branch_node_ids[0]]
        assert isinstance(branch_node, dict)
        branch_node["llm_context"] = {"memory": "node", "budget": "medium"}
        _ = await flow.save()

        # ResourceDefinition типа llm_context с rogue-ключом
        definition = ResourceDefinition(
            resource_id=f"strip-ctx-{unique_id}",
            resource_type=ResourceType.LLM_CONTEXT,
            config={"memory": "company", "profile": "standard", "compaction": "auto"},
            company_id=company_id,
            name=f"strip ctx {unique_id}",
        )
        _ = await ResourceDefinition.set(definition)

        return {
            "node_id": node_ids[0],
            "branch_id": branch_ids[0],
            "branch_node_id": branch_node_ids[0],
            "resource_id": definition.resource_id,
        }
    finally:
        clear_context()


async def test_strip_removes_memory_key_from_all_surfaces(di, crm_di) -> None:
    unique_id = "a1"
    company_id = f"strip-co-{unique_id}"
    ids = await _seed_company_with_rogue_keys(di, crm_di, company_id, unique_id)

    result = await llm_context_memory_key_strip(di=di)

    assert result["companies"] >= 1
    assert result["resource_definitions"] >= 1
    assert result["flow_configs"] >= 1

    # company metadata — memory вырезан, остальное цело
    fresh = await Company.get(company_id)
    llm_context = fresh.metadata["ai_providers"]["llm_context"]
    assert "memory" not in llm_context
    assert llm_context["profile"] == "standard"
    assert llm_context["retrieval"] == {"mode": "hybrid"}
    LLMContextPatch.model_validate(llm_context)

    set_context(_ctx(company_id, f"verify_{unique_id}"))
    try:
        # flow — memory вырезан из nodes и branches, остальные поля целы
        flow = await FlowConfig.current_for_flow("lara")
        node_ctx = flow.nodes[ids["node_id"]]["llm_context"]
        assert "memory" not in node_ctx
        assert node_ctx["profile"] == "compact"
        branch_ctx = flow.branches[ids["branch_id"]].nodes[ids["branch_node_id"]]["llm_context"]
        assert "memory" not in branch_ctx
        assert branch_ctx["budget"] == "medium"
        LLMContextPatch.model_validate(node_ctx)
    finally:
        clear_context()

    # resource definition — memory вырезан, остальное цело
    defs = await ResourceDefinition.objects.all()
    target = [d for d in defs if d.resource_id == ids["resource_id"]]
    assert len(target) == 1
    assert "memory" not in target[0].config
    assert target[0].config["compaction"] == "auto"
    LLMContextPatch.model_validate(target[0].config)


async def test_strip_idempotent_noop_on_repeat(di, crm_di) -> None:
    unique_id = "b2"
    company_id = f"strip-co-{unique_id}"
    await _seed_company_with_rogue_keys(di, crm_di, company_id, unique_id)

    first = await llm_context_memory_key_strip(di=di)
    assert first["companies"] >= 1

    set_context(_ctx(company_id, f"ver_{unique_id}"))
    try:
        flow_after_first = await FlowConfig.current_for_flow("lara")
        version_after_first = flow_after_first.version
    finally:
        clear_context()

    second = await llm_context_memory_key_strip(di=di)

    set_context(_ctx(company_id, f"ver2_{unique_id}"))
    try:
        flow_after_second = await FlowConfig.current_for_flow("lara")
        # no-op: версия не плодится повторным прогоном (dedup по content_signature)
        assert flow_after_second.version == version_after_first
    finally:
        clear_context()

    fresh = await Company.get(company_id)
    assert "memory" not in fresh.metadata["ai_providers"]["llm_context"]
    # вторая компания уже чиста — companies-счётчик не растёт от неё
    assert second["companies"] <= first["companies"]
