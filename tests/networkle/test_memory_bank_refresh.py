"""Контракт обновления банков, целостность источников и выбор редакций."""

import asyncio
import gzip
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from apps.networkle.di import NetworkleDi
from apps.networkle.models.memory_contracts import (
    MemoryManifest,
    MemoryPublishRequest,
)
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.services.memory_bank_service import MemoryBankPlan
from apps.networkle.services.publication_search import recall_release, search_release
from core.authz.errors import AuthzDenied
from core.clients.networkle_memory import PublicationRecallRequest
from core.clients.pravo import PravoClientError
from core.clients.pravo_publications import PravoPage
from core.errors.boundary import PlatformConflictError
from core.models.identity_models import SYSTEM_COMPANY_ID

_BANK = Path(__file__).resolve().parents[2] / "apps/networkle/memory_banks/ru-law.json"


def test_reviewed_sources() -> None:
    plan = MemoryBankPlan.load(_BANK)
    proof = plan.sources[0]
    proofs = {source.card.url: source for source in plan.sources}
    for article in plan.release.manifest.articles:
        source = proofs[article.source_url]
        assert article.source_sha256 == source.sha256
        assert article.period is not None
        assert f"№ {source.card.number} от {source.card.issued:%d.%m.%Y}" in article.title
        assert "стр." in article.text
    with pytest.raises(PravoClientError):
        proof.verify(proof.card, b"%PDF-damaged")
    with pytest.raises(ValidationError):
        _ = MemoryBankPlan(
            release=plan.release, previous_sha256=plan.previous_sha256, sources=plan.sources[1:]
        )
    first = plan.release.manifest.articles[0].model_copy(update={"related": []})
    with pytest.raises(ValidationError, match="Overlapping"):
        _ = MemoryManifest(articles=[first, first])


def test_publication_page_completeness() -> None:
    card = MemoryBankPlan.load(_BANK).sources[0].card
    day = date(2023, 6, 28)
    assert card.published == day
    assert card.issued == date(2023, 6, 27)
    page = PravoPage(
        items=[card], itemsTotalCount=1, itemsPerPage=200, currentPage=1, pagesTotalCount=1
    )
    page.validate_page(day, 1, 1)
    with pytest.raises(PravoClientError):
        page.validate_page(date(2000, 1, 1), 1, 1)
    with pytest.raises(PravoClientError):
        page.validate_page(day, 2, 1)
    page.items.clear()
    with pytest.raises(PravoClientError):
        page.validate_page(day, 1, 1)


@pytest.mark.parametrize(
    ("day", "number", "excluded_index"),
    [
        ("31.08.2024", "35-П", 1),
        ("01.09.2024", "91-ФЗ", 2),
        ("31.08.2026", "91-ФЗ", 2),
        ("2026-09-01", "144-ФЗ", 1),
    ],
)
def test_effective_date_filters_related_evidence(
    day: str, number: str, excluded_index: int
) -> None:
    plan = MemoryBankPlan.load(_BANK)
    row = MemoryRelease.from_request(SYSTEM_COMPANY_ID, plan.release)
    result = search_release(
        row,
        PublicationRecallRequest(
            publication_id=row.publication_id, query=f"Сверхурочная работа на {day}"
        ),
    )
    assert number in result.items[0].name
    excluded = f"{row.release_id}/{excluded_index}"
    assert all(
        item.entity_id != excluded and excluded not in item.evidence_entity_ids
        for item in result.items
    )


def test_complete_match_prevents_expansion_from_partial_hits() -> None:
    plan = MemoryBankPlan.load(_BANK)
    row = MemoryRelease.from_request(SYSTEM_COMPANY_ID, plan.release)
    result = search_release(
        row,
        PublicationRecallRequest(
            publication_id=row.publication_id, query="средний заработок", as_of=date(2026, 12, 14)
        ),
    )
    assert len(result.items) == 1
    assert result.items[0].source_url == "http://publication.pravo.gov.ru/document/0001202504250031"


def test_expired_provision_and_ambiguous_dates() -> None:
    plan = MemoryBankPlan.load(_BANK)
    row = MemoryRelease.from_request(SYSTEM_COMPANY_ID, plan.release)
    request = PublicationRecallRequest(
        publication_id=row.publication_id, query="средний заработок", as_of=date(2031, 9, 1)
    )
    assert all("№ 540" not in item.name for item in search_release(row, request).items)
    request.as_of = None
    request.query = "ст. 152 на 31.02.2025"
    assert not search_release(row, request).items
    request.query = "ст. 152 на 01.01.2025 и на 01.01.2026"
    assert not search_release(row, request).items


@pytest.mark.asyncio
async def test_refresh_concurrency_and_withdrawal(networkle_di: NetworkleDi, unique_id: str) -> None:
    with pytest.raises(AuthzDenied):
        _ = await networkle_di.memory_bank_service.refresh("another-company", "forbidden")
    publisher = SYSTEM_COMPANY_ID
    draft = MemoryPublishRequest.model_validate(
        {
            "publication_id": f"guide-{unique_id.lower()}",
            "revision": 1,
            "title": "Guide",
            "description": "First",
            "manifest": {
                "articles": [
                    {"title": "Title", "text": "Body", "source_url": "https://example.org/guide"}
                ]
            },
        }
    )
    results = await asyncio.gather(
        MemoryRelease.publish(publisher, draft, reconcile=True),
        MemoryRelease.publish(publisher, draft, reconcile=True),
    )
    assert sum(created for _, created in results) == 1
    first = results[0][0]
    changed = draft.model_copy(update={"description": "Second"})
    with pytest.raises(PlatformConflictError):
        _ = await MemoryRelease.publish(publisher, changed, reconcile=True)
    changed.revision = 2
    with pytest.raises(PlatformConflictError):
        _ = await MemoryRelease.publish(
            publisher, changed, reconcile=True, previous_sha256="0" * 64
        )
    second, created = await MemoryRelease.publish(
        publisher, changed, reconcile=True, previous_sha256=first.fingerprint()
    )
    assert created and second.revision == 2
    with pytest.raises(PlatformConflictError):
        await MemoryRelease.revoke(publisher, first.publication_id, 1)
    await MemoryRelease.revoke(publisher, first.publication_id, 2)
    changed.revision = 3
    withdrawn, created = await MemoryRelease.publish(
        publisher, changed, reconcile=True, previous_sha256=second.fingerprint()
    )
    assert withdrawn.withdrawn and not created


def test_code_snapshot_integrity_and_lineage() -> None:
    plan = MemoryBankPlan.load(_BANK)
    assert plan.code is not None
    edition = plan.snapshot()
    assert len(edition.articles) == 540
    assert sum(article.repealed for article in edition.articles) == 5
    original = _BANK.parent / "sources" / f"{plan.code.document_hash}.html.gz"
    raw = gzip.decompress(original.read_bytes())
    with pytest.raises(PravoClientError, match="Truncated"):
        _ = plan.code.parse(raw[:-100], edition.url)
    with pytest.raises(PravoClientError, match="content"):
        _ = plan.code.parse(raw.replace(b"p3143", b"p3144"), edition.url)
    request, _ = plan.materialize(edition, None)
    row = MemoryRelease.from_request(SYSTEM_COMPANY_ID, request)
    with pytest.raises(PlatformConflictError, match="same effective"):
        _ = plan.materialize(replace(edition, digest="a" * 64), row)
    with pytest.raises(ValueError, match="Future"):
        _ = plan.materialize(replace(edition, as_of=date.max), row)
    with pytest.raises(PlatformConflictError, match="stale"):
        _ = plan.materialize(replace(edition, as_of=date.min), row)


@pytest.mark.asyncio
async def test_install_reviewed_edition(networkle_di: NetworkleDi, unique_id: str) -> None:
    _ = networkle_di
    plan = MemoryBankPlan.load(_BANK)
    key = f"law-{unique_id.lower()}"
    plan.release.publication_id = key
    base, _ = await MemoryRelease.publish(SYSTEM_COMPANY_ID, plan.release, reconcile=True)
    row, created = await plan.install_snapshot(base)
    assert created and row.revision == base.revision + 1
    current = await MemoryRelease.first_by_revision_desc(key)
    assert current is not None and current.fingerprint() == row.fingerprint()
    again, created = await plan.install_snapshot(current)
    assert not created and again.revision == row.revision
    replay, previous = plan.materialize(plan.snapshot(), current)
    assert MemoryRelease.from_request(SYSTEM_COMPANY_ID, replay).fingerprint() == previous
    assert previous == row.fingerprint()
    with pytest.raises(PlatformConflictError, match="provenance"):
        _ = await MemoryRelease.publish(SYSTEM_COMPANY_ID, replay)
    for query, title in [
        ("ст. 152 на 31.08.2026", "91-ФЗ"),
        ("ст. 152 на 01.09.2026", "Статья 152 ТК РФ"),
        ("ст. 7", "Утратила силу"),
        ("ст. 341.1-4", "Статья 341.1-4 ТК РФ"),
        ("ст. 329.1", "Статья 329.1 ТК РФ"),
    ]:
        result = search_release(row, PublicationRecallRequest(publication_id=key, query=query))
        assert title in result.items[0].name
    result = search_release(row, PublicationRecallRequest(publication_id=key, query="ст. 152"))
    assert result.items[0].source_url and result.items[0].source_url.endswith("#p3143")
    assert "Статья 153" in result.items[1].name and result.items[1].match_types == ["graph"]
    # Моделируем сводную редакцию с отменой статьи 153. В поставку она не попадает.
    source = plan.snapshot()
    changed = replace(source, as_of=date(2026, 10, 1), digest="b" * 64)
    missing = replace(changed, articles=source.articles[:-1])
    with pytest.raises(PlatformConflictError, match="Missing articles"):
        _ = plan.materialize(missing, row)
    article = next(item for item in changed.articles if item.number == "153")
    article.title = ""
    article.paragraphs = ["(Статья утратила силу)"]
    updated, expected = plan.materialize(changed, row)
    latest, created = await MemoryRelease.publish(
        SYSTEM_COMPANY_ID, updated, reconcile=True, previous_sha256=expected
    )
    assert created and latest.revision == row.revision + 1
    recall = PublicationRecallRequest(publication_id=key, query="ст. 152 на 01.10.2026")
    after = await recall_release(latest, recall)
    assert len(after.items) == 1 and not after.items[0].evidence_entity_ids
    recall.query = "ст. 153 на 01.10.2026"
    repeal = await recall_release(latest, recall)
    assert "Утратила силу" in repeal.items[0].name
    recall.query = "ст. 152 на 30.09.2026"
    before = await recall_release(latest, recall)
    assert before.revision == latest.revision
    assert before.items[1].entity_id.startswith(f"{row.release_id}/")
    assert "Статья 153" in before.items[1].name
    await MemoryRelease.revoke(SYSTEM_COMPANY_ID, key, latest.revision)
    withdrawn, created = await plan.install_snapshot(
        await MemoryRelease.first_by_revision_desc(key)
    )
    assert withdrawn.withdrawn and not created


def test_civil_code_questions_keep_the_article_and_source() -> None:
    plan = MemoryBankPlan.load(_BANK.with_name("ru-civil-2.json"))
    edition = plan.snapshot()
    request, _ = plan.materialize(edition, None)
    row = MemoryRelease.from_request(SYSTEM_COMPANY_ID, request)
    for query in (
        "Снимаем офис за 300 000 ₽. Сравни повышение аренды на 5% и 20%. Что об изменении арендной платы в ГК РФ?",
        "Вместо соглашения сторон арендодатель вправе повысить плату, предупредив за 30 дней. Что меняется?",
        "О чём п. 3 ст. 614 ГК РФ?",
    ):
        search = PublicationRecallRequest(publication_id=row.publication_id, query=query, max_tokens=750)
        hit = search_release(row, search).items[0]
        assert hit.name.startswith("Статья 614 ГК РФ")
        assert "по соглашению сторон" in hit.content
        assert hit.source_url == f"{edition.url}#p690"
    search.query = "Статья 152 ТК РФ"
    assert search_release(row, search).items == []
    search.query = "ст. 614 ГК РФ на 01.01.2020"
    assert search_release(row, search).items == []
