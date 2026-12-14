"""Офлайн-выпуск каталога для сквозных проверок без HTTP-запросов к издателю."""

from pathlib import Path

import pytest_asyncio

from apps.crm.di import CrmDi
from apps.crm.models.memory_release import MemoryRelease
from apps.crm.services.memory_bank_service import MemoryBankPlan
from core.models.identity_models import SYSTEM_COMPANY_ID


@pytest_asyncio.fixture
async def labor_law_revision(crm_di: CrmDi) -> int:
    _ = crm_di
    path = Path(__file__).resolve().parents[2] / "apps/crm/memory_banks/ru-law.json"
    plan = MemoryBankPlan.load(path)
    row, _ = await MemoryRelease.publish(
        SYSTEM_COMPANY_ID, plan.release, reconcile=True, previous_sha256=plan.previous_sha256
    )
    assert not row.withdrawn
    return row.revision
