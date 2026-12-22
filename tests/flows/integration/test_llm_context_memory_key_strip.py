# -*- coding: utf-8 -*-
"""Strict-тесты llm_context_memory_key_strip: strip мёртвого memory-ключа.

Доказывает на реальной инфраструктуре:
- memory вырезан из company metadata, ResourceDefinition и FlowConfig (nodes+branches)
- остальные поля каждой поверхности нетронуты
- вырезанный конфиг принимает строгая LLMContextPatch (интеграционное доказательство)
- повторный прогон — no-op, версии не плодятся
"""

from __future__ import annotations

import pytest

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.resource import ResourceDefinition, ResourceType
from apps.flows.src.tasks.llm_context_memory_key_strip_tasks import llm_context_memory_key_strip
from core.context import require_context
from core.llm_context.models import LLMContextPatch
from core.models.identity_models import Company
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import Principal

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


@pytest.fixture
async def rogue_keys(lara_owner: Principal, unique_id: str) -> dict[str, str]:
    company_id = lara_owner.company_id
    async with lara_owner.context():
        company = await Company.get(company_id)
        assert company is not None
        company.metadata["ai_providers"] = {
            "llm_context": {"memory": "session", "profile": "standard", "retrieval": {"mode": "hybrid"}},
        }
        _ = await company.save(update_fields=["metadata"])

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


async def _company_patch(company_id: str) -> JsonObject:
    fresh = await Company.get(company_id)
    assert fresh is not None
    providers = require_json_object(fresh.metadata["ai_providers"])
    return require_json_object(providers["llm_context"])


async def test_strip_removes_memory_key_from_all_surfaces(
    di, lara_owner: Principal, rogue_keys: dict[str, str],
) -> None:
    company_id = lara_owner.company_id
    result = await llm_context_memory_key_strip(di=di, company_id=company_id)
    assert result == {"status": "completed", "companies": 1, "resource_definitions": 1, "flow_configs": 1}

    patch = await _company_patch(company_id)
    assert patch == {"profile": "standard", "retrieval": {"mode": "hybrid"}}
    _ = LLMContextPatch.model_validate(patch)

    async with lara_owner.context():
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None and flow.nodes
        node = require_json_object(flow.nodes[rogue_keys["node_id"]]["llm_context"])
        assert node == {"profile": "compact"}
        _ = LLMContextPatch.model_validate(node)
        branch = flow.branches[rogue_keys["branch_id"]]
        assert branch.nodes
        assert branch.nodes[rogue_keys["branch_node_id"]]["llm_context"] == {"budget": "medium"}

        definition = await ResourceDefinition.get(
            ResourceDefinition.resource_row_id_for_active_company(rogue_keys["resource_id"])
        )
        assert definition is not None
        assert definition.config == {"profile": "standard", "compaction": "auto"}
        _ = LLMContextPatch.model_validate(definition.config)


@pytest.mark.usefixtures("rogue_keys")
async def test_strip_idempotent_noop_on_repeat(di, lara_owner: Principal) -> None:
    async with lara_owner.context() as before:
        first = await llm_context_memory_key_strip(di=di, company_id=lara_owner.company_id)
        assert first["companies"] == 1 and require_context() is before
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        second = await llm_context_memory_key_strip(di=di, company_id=lara_owner.company_id)
        assert second == {"status": "completed", "companies": 0, "resource_definitions": 0, "flow_configs": 0}
        current = await FlowConfig.current_for_flow("lara")
        assert current is not None and current.version == flow.version
        assert "memory" not in await _company_patch(lara_owner.company_id)


@pytest.mark.usefixtures("rogue_keys")
async def test_strip_does_not_change_another_company(di, lara_owner: Principal, unique_id: str) -> None:
    result = await llm_context_memory_key_strip(di=di, company_id=f"empty-{unique_id}")
    assert result == {"status": "completed", "companies": 0, "resource_definitions": 0, "flow_configs": 0}
    assert (await _company_patch(lara_owner.company_id))["memory"] == "session"
