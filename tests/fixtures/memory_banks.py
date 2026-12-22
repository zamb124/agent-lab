"""Офлайн-выпуск каталога для сквозных проверок без HTTP-запросов к издателю."""

from pathlib import Path

import pytest_asyncio

from apps.networkle.di import NetworkleDi
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.services.memory_bank_service import MemoryBankPlan
from core.models.identity_models import SYSTEM_COMPANY_ID


@pytest_asyncio.fixture
async def labor_law_revision(networkle_di: NetworkleDi) -> int:
    _ = networkle_di
    path = Path(__file__).resolve().parents[2] / "apps/networkle/memory_banks/ru-law.json"
    plan = MemoryBankPlan.load(path)
    row, _ = await MemoryRelease.publish(
        SYSTEM_COMPANY_ID, plan.release, reconcile=True, previous_sha256=plan.previous_sha256
    )
    assert not row.withdrawn
    return row.revision


async def seed_memory_donor_bank(networkle_di, unique_id: str) -> None:
    """Precondition: банк из agent_memory template — donor типов памяти для lazy materialization.

    Production получает donor'а из company init; тестовая system-компания — нет,
    поэтому retain в personal падал 500 order-dependent (типы появлялись, только если
    другой тест успевал их материализовать раньше в общей pytest-сессии).
    """
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company, User

    _ = set_context(
        Context(
            user=User(user_id="seed-service", name="seed"),
            active_company=Company(company_id="system", name="system", subdomain=""),
            session_id=f"seed-donor-{unique_id}",
            channel="test",
            metadata={},
        )
    )
    try:
        _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
            f"donor-bank-{unique_id}", None, "agent_memory"
        )
    finally:
        clear_context()
