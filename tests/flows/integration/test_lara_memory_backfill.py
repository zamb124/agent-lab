# -*- coding: utf-8 -*-
"""Strict-тесты backfill памяти Lara для существующих компаний.

Контур: компания создана ДО появления памяти — её копия Lara без resources.memory.
Backfill обязан дописать canonical-ресурс и материализовать namespace, при этом:
- уже существующий ключ memory (кастомизация) — не трогаем никогда
- компания без Lara — no-op
- повторный запуск — идемпотентен
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader
from apps.flows.src.tasks.lara_memory_backfill_tasks import lara_memory_backfill
from core.context import clear_context, set_context
from core.identity.company_membership import (
    ensure_system_actor_membership,
    set_company_member_roles,
)
from core.models.context_models import Context
from core.models.identity_models import Company, User

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _company_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"bf_{tag}",
        channel="test",
        metadata={},
    )


async def _setup_lara_without_memory(
    di,
    crm_di,
    company_id: str,
    owner_id: str,
    unique_id: str,
) -> None:
    """Компания с копией Lara БЕЗ memory — состояние компании, созданной до памяти."""
    company = Company(
        company_id=company_id,
        name=f"Company {company_id}",
        subdomain=f"bf-{unique_id}",
        owner_user_id=owner_id,
        members={},
    )
    _ = await Company.set(company)
    owner = User(user_id=owner_id, name=f"User {owner_id}")
    _ = await User.set(owner)
    _ = await set_company_member_roles(
        authz=di.authz_service, company=company, user=owner, roles=["owner"]
    )

    set_context(_company_context(company_id, owner_id, f"seed_{unique_id}"))
    try:
        await ensure_system_actor_membership(authz=di.authz_service, company_id=company_id)
        _ = await crm_di.company_init_service.initialize_company(company_id)
        # tools в БД до бандлов — каноничный порядок init_company_resources
        from apps.flows.src.services.flows_loader import load_tools_to_db

        _ = await load_tools_to_db(
            flow_access_service=di.flow_access_service,
            company_id=company_id,
        )
        # реальный loader-path копирует Lara — как init компании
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
        resources_without_memory = {k: v for k, v in flow.resources.items() if k != "memory"}
        _ = await FlowConfig.create_version(flow.model_copy(update={"resources": resources_without_memory}))
    finally:
        clear_context()


async def test_backfill_adds_memory_and_provisions_namespace(
    di,
    crm_di,
    unique_id: str,
) -> None:
    company_id = f"bfco-{unique_id}"
    owner_id = f"bfowner-{unique_id}"
    await _setup_lara_without_memory(di, crm_di, company_id, owner_id, unique_id)

    result = await lara_memory_backfill(company_id, di=di)
    assert result["status"] == "backfilled", f"backfill не отработал: {result}"

    set_context(_company_context(company_id, owner_id, f"check_{unique_id}"))
    try:
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        assert "memory" in flow.resources, "memory resource не дописан в копию Lara"
        memory_ref = flow.resources["memory"]
        assert memory_ref.config is not None
        assert memory_ref.config.get("namespace") == "lara-memory"
        assert memory_ref.config.get("capture_enabled") is True
        assert memory_ref.config.get("reflect_enabled") is True

        # namespace материализован в CRM — recall/retain не упадут в runtime
        namespace = await crm_di.namespace_service.get("lara-memory")
        assert namespace is not None, "банк lara-memory не provisioned"
    finally:
        clear_context()

    # идемпотентность: повторный запуск — already_present, версия не плодится бессмысленно
    result2 = await lara_memory_backfill(company_id, di=di)
    assert result2["status"] == "already_present", f"повторный backfill не идемпотентен: {result2}"


async def test_backfill_never_overwrites_customized_memory(
    di,
    crm_di,
    unique_id: str,
) -> None:
    company_id = f"bfcust-{unique_id}"
    owner_id = f"bfcow-{unique_id}"
    await _setup_lara_without_memory(di, crm_di, company_id, owner_id, unique_id)

    # первая заливка — memory появляется
    result = await lara_memory_backfill(company_id, di=di)
    assert result["status"] == "backfilled"

    # компания кастомизирует память: отключает capture
    set_context(_company_context(company_id, owner_id, f"cust_{unique_id}"))
    try:
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        memory_ref = flow.resources["memory"]
        custom_config = dict(memory_ref.config or {})
        custom_config["capture_enabled"] = False
        custom_config["recall_budget"] = "narrow"
        customized_ref = memory_ref.model_copy(update={"config": custom_config})
        resources = dict(flow.resources)
        resources["memory"] = customized_ref
        _ = await FlowConfig.create_version(flow.model_copy(update={"resources": resources}))
    finally:
        clear_context()

    # повторный backfill — кастомизация НЕ затирается
    result2 = await lara_memory_backfill(company_id, di=di)
    assert result2["status"] == "already_present"

    set_context(_company_context(company_id, owner_id, f"verify_{unique_id}"))
    try:
        flow_after = await FlowConfig.current_for_flow("lara")
        assert flow_after is not None
        config_after = flow_after.resources["memory"].config or {}
        assert config_after.get("capture_enabled") is False, (
            f"УТЕЧКА кастомизации: backfill затёр capture_enabled: {config_after}"
        )
        assert config_after.get("recall_budget") == "narrow", (
            f"УТЕЧКА кастомизации: backfill затёр recall_budget: {config_after}"
        )
    finally:
        clear_context()
