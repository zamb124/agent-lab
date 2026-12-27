"""Офлайн-выпуск каталога для сквозных проверок без HTTP-запросов к издателю."""

from pathlib import Path

import pytest_asyncio

from apps.networkle.di import NetworkleDi
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.services.memory_bank_service import MemoryBankPlan
from core.models.identity_models import SYSTEM_COMPANY_ID
from tests.fixtures.auth import service_client_asgi_auth_context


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


async def seed_memory_bank(networkle_di: NetworkleDi, bank: str, headers: dict[str, str]) -> None:
    """Create the bank and its embeddings under the authenticated company owner."""
    with service_client_asgi_auth_context(headers):
        _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
            bank, None, "agent_memory"
        )
