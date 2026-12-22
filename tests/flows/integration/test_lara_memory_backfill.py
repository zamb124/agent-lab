# -*- coding: utf-8 -*-
"""Strict-тесты backfill памяти Lara для существующих компаний.

Контур: компания создана ДО появления памяти — её копия Lara без resources.memory.
Backfill обязан дописать canonical-ресурс и материализовать namespace, при этом:
- уже существующий ключ memory (кастомизация) — не трогаем никогда
- компания без Lara — no-op
- повторный запуск — идемпотентен
"""

from __future__ import annotations

import pytest

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.tasks.lara_memory_backfill_tasks import lara_memory_backfill
from core.identity.company_membership import (
    ensure_system_actor_membership,
)
from tests.fixtures.auth import Principal

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


@pytest.fixture
async def lara_without_memory(di, lara_owner: Principal) -> Principal:
    await ensure_system_actor_membership(authz=di.authz_service, company_id=lara_owner.company_id)
    async with lara_owner.context():
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None and "memory" in flow.resources
        resources = dict(flow.resources)
        del resources["memory"]
        _ = await FlowConfig.create_version(flow.model_copy(update={"resources": resources}))
    return lara_owner


async def test_backfill_adds_memory_and_provisions_namespace(
    di,
    networkle_di,
    lara_without_memory: Principal,
) -> None:
    company_id = lara_without_memory.company_id

    result = await lara_memory_backfill(company_id, di=di)
    assert result["status"] == "backfilled", f"backfill не отработал: {result}"

    async with lara_without_memory.context():
        flow = await FlowConfig.current_for_flow("lara")
        assert flow is not None
        assert "memory" in flow.resources, "memory resource не дописан в копию Lara"
        memory_ref = flow.resources["memory"]
        assert memory_ref.config is not None
        assert memory_ref.config.get("namespace") == "lara-memory"
        assert memory_ref.config.get("capture_enabled") is True
        assert memory_ref.config.get("reflect_enabled") is True

        # namespace материализован в NETWORKLE — recall/retain не упадут в runtime
        namespace = await networkle_di.namespace_service.get("lara-memory")
        assert namespace is not None, "банк lara-memory не provisioned"

    # идемпотентность: повторный запуск — already_present, версия не плодится бессмысленно
    result2 = await lara_memory_backfill(company_id, di=di)
    assert result2["status"] == "already_present", f"повторный backfill не идемпотентен: {result2}"


async def test_backfill_never_overwrites_customized_memory(
    di,
    networkle_di,
    lara_without_memory: Principal,
) -> None:
    company_id = lara_without_memory.company_id

    # первая заливка — memory появляется
    result = await lara_memory_backfill(company_id, di=di)
    assert result["status"] == "backfilled"

    # компания кастомизирует память: отключает capture
    async with lara_without_memory.context():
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

    # повторный backfill — кастомизация НЕ затирается
    result2 = await lara_memory_backfill(company_id, di=di)
    assert result2["status"] == "already_present"

    async with lara_without_memory.context():
        flow_after = await FlowConfig.current_for_flow("lara")
        assert flow_after is not None
        config_after = flow_after.resources["memory"].config or {}
        assert config_after.get("capture_enabled") is False, (
            f"УТЕЧКА кастомизации: backfill затёр capture_enabled: {config_after}"
        )
        assert config_after.get("recall_budget") == "narrow", (
            f"УТЕЧКА кастомизации: backfill затёр recall_budget: {config_after}"
        )
