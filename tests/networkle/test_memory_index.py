"""Миграция индекса, идемпотентность, переход между статусами и отзыв."""

from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest

from apps.networkle.di import NetworkleDi
from apps.networkle.models.memory_document import DocumentIdentityConflict, MemoryDocument
from apps.networkle.models.memory_feed import MemoryFeed
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.services.memory_index import MemoryIndexPlan
from apps.networkle.services.publication_search import recall_release
from core.clients.networkle_memory import PublicationRecallRequest
from core.clients.pravo import PravoClientError
from core.clients.pravo_catalog import catalog_records
from core.errors.boundary import PlatformConflictError
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.types import JsonObject

_BANKS = Path(__file__).resolve().parents[2] / "apps/networkle/memory_banks"


def test_legislation_source_rejects_broken_pages() -> None:
    with pytest.raises(PravoClientError):
        _ = catalog_records({}, "c000000000", 1)
    with pytest.raises(PravoClientError):
        _ = catalog_records({"page": 1, "pageSize": 200, "docs": []}, "c000000000", 2)


def test_legislation_last_page_reports_actual_size() -> None:
    plan = MemoryIndexPlan.model_validate_json((_BANKS / "indexes/ru-legislation.json").read_bytes())
    records = plan.records[:182]
    page: JsonObject = {
        "page": 1241, "pageSize": 182,
        "docs": [row.model_dump(mode="json") for row in records],
        "wording": {"sort": ["-date", "-number", "rank", "type"]},
    }
    assert catalog_records(page, plan.bases[0], 1241) == records
    with pytest.raises(PravoClientError):
        _ = catalog_records({**page, "pageSize": 200}, plan.bases[0], 1241)


@pytest.mark.asyncio
async def test_indexed_publication_history(networkle_di: NetworkleDi) -> None:
    _ = networkle_di
    plan = MemoryIndexPlan.model_validate_json(
        (_BANKS / "indexes/ru-legislation.json").read_bytes()
    )
    key = f"index-{uuid4().hex}"
    plan.publication_id = key
    batch = plan.snapshot(_BANKS / "sources")
    feed = MemoryFeed(feed_id=f"{key}/first", page=2)
    assert await plan.commit(batch, feed) == (1, len(batch))
    assert await plan.commit(batch) == (1, 0)
    counters = await MemoryDocument.coverage(key)
    assert counters == {"records": 210, "active": 179, "texts": 17, "verified": 15}
    latest = await MemoryRelease.first_by_revision_desc(key)
    assert latest is not None
    request = PublicationRecallRequest(publication_id=key, query="персональных данных")
    found = await recall_release(latest, request)
    assert "152-ФЗ" in found.items[0].name and "Фрагмент" in found.items[0].content
    request.query = "Какие права даёт закон о персональных данных, если у нас в штате 38 человек?"
    found = await recall_release(latest, request)
    assert "152-ФЗ" in found.items[0].name and "Фрагмент" in found.items[0].content
    request.query = "Что такое персональные данные по статье 3 закона о персональных данных № 152-ФЗ?"
    found = await recall_release(latest, request)
    assert "Статья 3." in found.items[0].content
    assert "прямо или косвенно" in found.items[0].content
    assert "Статья 4." not in found.items[0].content
    request.as_of = date(1990, 1, 1)
    assert not (await recall_release(latest, request)).items
    request.as_of = None
    request.query = "1682"
    assert "Постановление Правительства" in (await recall_release(latest, request)).items[0].name
    record = next(row for row in plan.records if row.adoption.endswith("№ 1682"))
    updated = plan.document(record.model_copy(update={"hash": "a" * 64}))
    assert await plan.commit([updated]) == (2, 1)
    revision = await MemoryRelease.first_by_revision_desc(key)
    assert revision is not None
    changed = await recall_release(revision, request)
    assert "Только карточка" in changed.items[0].content
    assert "Фрагмент" in (await recall_release(latest, request)).items[0].content
    repealed = plan.document(record.model_copy(update={"state": "Утратил силу"}))
    assert await plan.commit([repealed]) == (3, 1)
    current = await MemoryRelease.first_by_revision_desc(key)
    assert current is not None and not (await recall_release(current, request)).items
    conflict = plan.document(record.model_copy(update={"adoption": "Другая публикация"}))
    feed.page = 10
    with pytest.raises(DocumentIdentityConflict):
        _ = await plan.commit([conflict], feed)
    stored = await MemoryFeed.get(feed.feed_id)
    assert stored is not None and stored.page == 2
    await MemoryRelease.revoke(SYSTEM_COMPANY_ID, key, current.revision)
    with pytest.raises(PlatformConflictError):
        _ = await plan.commit([updated])
