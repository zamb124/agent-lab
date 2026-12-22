"""Повторяемая сверка поставки с настоящим порталом, без записи в каталог."""

from datetime import date
from pathlib import Path

import pytest

from apps.networkle.di import NetworkleDi
from apps.networkle.services.memory_bank_service import MemoryBankPlan
from core.clients.pravo import PravoClient
from core.clients.pravo_publications import PravoPublicationClient
from core.platform_brand.resolver import require_brand_resolver

pytestmark = [pytest.mark.network, pytest.mark.asyncio]


@pytest.mark.timeout(600, func_only=True)
async def test_reviewed_bank_originals(networkle_di: NetworkleDi) -> None:
    _ = networkle_di
    client = PravoPublicationClient(require_brand_resolver())
    plans = Path(__file__).resolve().parents[2] / "apps/networkle/memory_banks"
    for path in sorted(plans.glob("*.json")):
        plan = MemoryBankPlan.load(path)
        if plan.code is not None:
            edition = await plan.code.fetch(PravoClient(require_brand_resolver()))
            assert edition.as_of >= plan.code.edition
            request, _ = plan.materialize(edition, None)
            assert request.manifest.edition is not None
            assert request.manifest.edition.source_sha256 == edition.digest
        for source in plan.sources:
            await client.verify(source)


@pytest.mark.timeout(300, func_only=True)
async def test_official_catalog_multi_page_day(networkle_di: NetworkleDi) -> None:
    _ = networkle_di
    client = PravoPublicationClient(require_brand_resolver())
    cards = await client.list_day(date(2024, 4, 22))
    assert len(cards) > 400
    assert len({card.identifier for card in cards}) == len(cards)
    assert any(card.eo_number == "0001202404220041" and card.number == "91-ФЗ" for card in cards)
