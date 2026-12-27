"""Сверка редакционных выпусков и закрытого журнала поступлений."""

import asyncio
import gzip
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from apps.networkle.models.memory_contracts import (
    MemoryEdition,
    MemoryManifest,
    MemoryPublishRequest,
)
from apps.networkle.models.memory_feed import MemoryFeed
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.models.memory_source_day import MemorySourceDay
from apps.networkle.services.code_edition import code_articles
from apps.networkle.services.memory_index import MemoryIndexPlan
from core.authz.errors import AuthzDenied
from core.clients.pravo import PravoClient
from core.clients.pravo_code import CodeEdition, PravoCode
from core.clients.pravo_publications import PravoPublicationClient, PravoSource
from core.config.models import DatabaseConfig
from core.db.advisory_lock import try_session_advisory_lock
from core.errors.boundary import PlatformConflictError
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.platform_brand.resolver import require_brand_resolver
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow

logger = get_logger(__name__)
_BANKS = Path(__file__).resolve().parents[1] / "memory_banks"


class MemoryBankPlan(StrictBaseModel):
    release: MemoryPublishRequest
    previous_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    code: PravoCode | None = None
    sources: list[PravoSource] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        if (self.release.revision > 1) != (self.previous_sha256 is not None):
            raise ValueError("A new revision requires the previous release fingerprint")
        if self.release.manifest.edition is not None:
            raise ValueError("Source provenance must be generated during refresh")
        articles = self.release.manifest.articles
        pins = {source.card.url: source.sha256 for source in self.sources}
        if len(pins) != len(self.sources):
            raise ValueError("Duplicate publication source")
        if pins and set(pins) != {article.source_url for article in articles}:
            raise ValueError("Release sources must match the reviewed documents")
        for article in articles:
            digest = pins.get(article.source_url)
            if digest is None and "publication.pravo.gov.ru" in article.source_url:
                raise ValueError("Missing official publication proof")
            if article.source_sha256 is not None and article.source_sha256 != digest:
                raise ValueError("Unverified article digest")
            article.source_sha256 = digest
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        plan = cls.model_validate_json(path.read_bytes())
        if plan.release.publication_id != path.stem:
            raise ValueError(f"Memory bank identifier does not match {path.name}")
        return plan

    def snapshot(self) -> CodeEdition:
        """В поставке лежат оригиналы. Снимок проходит те же проверки, что и загрузка."""
        if self.code is None:
            raise ValueError("Missing consolidated source")
        directory = _BANKS / "sources"
        for source in self.sources:
            pdf = directory / f"{source.card.eo_number}.pdf"
            source.verify(source.card, pdf.read_bytes())
        raw = gzip.decompress((directory / f"{self.code.document_hash}.html.gz").read_bytes())
        url = PravoClient.legislation_document_api_url(self.code.document_hash)
        return self.code.parse(raw, url)

    async def install_snapshot(self, current: MemoryRelease | None) -> tuple[MemoryRelease, bool]:
        if current is not None:
            if current.withdrawn:
                return current, False
            if current.revision >= self.release.revision and current.manifest.get("edition"):
                return current, False
        edition = await asyncio.to_thread(self.snapshot)
        request, expected = await asyncio.to_thread(self.materialize, edition, current)
        return await MemoryRelease.publish(
            SYSTEM_COMPANY_ID, request, reconcile=True, previous_sha256=expected
        )

    def materialize(
        self, edition: CodeEdition, current: MemoryRelease | None
    ) -> tuple[MemoryPublishRequest, str | None]:
        """Следующий выпуск только на известной базе или в той же цепочке источника."""
        if self.code is None:
            raise ValueError("Missing consolidated source")
        if edition.as_of > utcnow().astimezone(ZoneInfo("Europe/Moscow")).date():
            raise ValueError("Future edition cannot replace the current release")
        base = MemoryRelease.from_request(SYSTEM_COMPANY_ID, self.release).fingerprint()
        previous = self.previous_sha256
        revision = self.release.revision
        if current is not None and current.revision >= revision:
            prior = MemoryManifest.model_validate(current.manifest)
            existing = prior.edition
            previous = current.fingerprint()
            if existing is None:
                if previous != base:
                    raise PlatformConflictError("Unrecognized editorial release")
            elif existing.base_sha256 != base or existing.as_of > edition.as_of:
                raise PlatformConflictError("Source lineage mismatch or stale edition")
            elif existing.as_of == edition.as_of:
                if existing.source_sha256 != edition.digest:
                    raise PlatformConflictError("Changed source for the same effective date")
                revision = current.revision
            elif existing.as_of < edition.as_of:
                prior_numbers = {item.locator for item in prior.articles if item.locator}
                if prior_numbers.difference(row.number for row in edition.articles):
                    raise PlatformConflictError("Missing articles without a repeal notice")
            if existing is None or existing.as_of < edition.as_of:
                revision = current.revision + 1
        editorial = self.release.manifest.articles
        if edition.as_of > self.code.edition:
            editorial = [
                article.model_copy(
                    update={
                        "period": article.period.model_copy(update={"valid_until": edition.as_of})
                    }
                )
                if article.period
                and article.period.includes(edition.as_of)
                and article.period.valid_from < edition.as_of
                else article
                for article in editorial
            ]
        extracted = code_articles(edition, self.code.abbreviation, len(editorial))
        manifest = MemoryManifest(
            articles=[*editorial, *extracted],
            edition=MemoryEdition(
                base_sha256=base, as_of=edition.as_of, source_sha256=edition.digest
            ),
        )
        description = (
            f"{self.code.name}. Редакция от {edition.as_of:%d.%m.%Y}. "
            f"Статей с учётом отметок об отмене — {len(edition.articles)}. "
            f"{self.release.description}"
        )
        return MemoryPublishRequest(
            publication_id=self.release.publication_id,
            title=self.release.title,
            description=description,
            manifest=manifest,
            revision=revision,
        ), previous


def _fresh(checked_at: datetime) -> bool:
    return checked_at > utcnow() - timedelta(days=1)


class MemoryBankService:
    def __init__(self, database: DatabaseConfig) -> None:
        self._networkle_url: str | None = database.networkle_url

    async def refresh(self, company_id: str, schedule_task_id: str) -> JsonObject:
        if company_id != SYSTEM_COMPANY_ID:
            raise AuthzDenied("Only the system company can refresh public banks")
        async with try_session_advisory_lock(self._networkle_url, "networkle.memory_banks") as acquired:
            if not acquired:
                return {"status": "busy"}
            paths = sorted(_BANKS.glob("*.json"))
            indexes = sorted((_BANKS / "indexes").glob("*.json"))
            if set(path.stem for path in indexes).intersection(path.stem for path in paths):
                raise ValueError("Duplicate public bank definition")
            if not paths and not indexes:
                raise ValueError("Missing memory bank definitions")
            resolver = require_brand_resolver()
            client = PravoPublicationClient(resolver)
            ips = PravoClient(resolver)
            results: JsonObject = {}
            failures: list[Exception] = []
            for path in indexes:
                try:
                    index = MemoryIndexPlan.model_validate_json(path.read_bytes())
                    if index.publication_id != path.stem:
                        raise ValueError("Index identifier does not match its filename")
                    results[path.stem] = await index.refresh(ips, _BANKS / "sources")
                    logger.info("networkle.memory_bank.indexed", bank=path.stem, stats=results[path.stem])
                except Exception as exc:
                    logger.exception("networkle.memory_bank.index_failed", bank=path.stem)
                    failures.append(exc)
            discover = False
            has_sources = False
            for path in paths:
                try:
                    plan = MemoryBankPlan.load(path)
                    current = await MemoryRelease.first_by_revision_desc(path.stem)
                    if current is not None and current.withdrawn:
                        results[path.stem] = {"withdrawn": True, "revision": current.revision}
                        continue
                    has_sources = has_sources or bool(plan.sources)
                    audit_id = f"{path.stem}/originals/{plan.release.revision}"
                    audit = await MemoryFeed.get(audit_id)
                    if current and audit and _fresh(audit.checked_at):
                        results[path.stem] = {"revision": current.revision, "created": False}
                        continue
                    discover = discover or bool(plan.sources)
                    request = plan.release
                    expected = plan.previous_sha256
                    installed = False
                    if plan.code is not None:
                        current, installed = await plan.install_snapshot(current)
                        if installed:
                            logger.info(
                                "networkle.memory_bank.installed",
                                bank=path.stem,
                                revision=current.revision,
                                articles=len(
                                    MemoryManifest.model_validate(current.manifest).articles
                                ),
                                sha256=current.fingerprint(),
                            )
                        edition = await plan.code.fetch(ips)
                        request, expected = await asyncio.to_thread(
                            plan.materialize, edition, current
                        )
                    for source in plan.sources:
                        await client.verify(source)
                    row, created = await MemoryRelease.publish(
                        company_id,
                        request,
                        reconcile=True,
                        previous_sha256=expected,
                    )
                    _ = await MemoryFeed.set(MemoryFeed(feed_id=audit_id))
                    results[path.stem] = {
                        "revision": row.revision,
                        "created": installed or created,
                        "articles": len(request.manifest.articles),
                        "withdrawn": row.withdrawn,
                        "sha256": row.fingerprint(),
                    }
                except Exception as exc:
                    logger.exception("networkle.memory_bank.refresh_failed", bank=path.stem)
                    failures.append(exc)
            days: JsonObject = {}
            if not discover and has_sources:
                latest = await MemorySourceDay.first_by_day_desc("publication.pravo.gov.ru")
                discover = latest is None or not _fresh(latest.checked_at)
            if discover:
                try:
                    yesterday = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date() - timedelta(
                        days=1
                    )
                    days = await self._discover(client, yesterday)
                except Exception as exc:
                    logger.exception("networkle.memory_bank.discovery_failed")
                    failures.append(exc)
            logger.info(
                "networkle.memory_bank.refresh",
                schedule_task_id=schedule_task_id,
                banks=results,
                days=days,
                failures=len(failures),
            )
            if failures:
                raise ExceptionGroup("Memory bank refresh incomplete", failures)
            return {"banks": results, "days": days}

    async def _discover(self, client: PravoPublicationClient, through: date) -> JsonObject:
        """Повторяем последний день и догоняем пропуски строго по порядку."""
        source = "publication.pravo.gov.ru"
        latest = await MemorySourceDay.first_by_day_desc(source)
        day = through - timedelta(days=2) if latest is None else latest.day
        counts: JsonObject = {}
        while day <= through and len(counts) < 8:
            cards = await client.list_day(day)
            catalog: JsonObject = {
                card.eo_number: require_json_object(
                    card.model_dump(mode="json", by_alias=True), "publication.card"
                )
                for card in cards
            }
            key = f"{source}:{day}"
            previous = await MemorySourceDay.get(key)
            if previous is not None and any(
                catalog.get(number) != card for number, card in previous.catalog.items()
            ):
                # Preserve the last verified snapshot. One revised day cannot block later days.
                logger.warning("networkle.memory_bank.source_day_changed", source=source, day=day.isoformat())
                counts[day.isoformat()] = "changed"
                day += timedelta(days=1)
                continue
            _ = await MemorySourceDay.set(
                MemorySourceDay(snapshot_id=key, source=source, day=day, catalog=catalog)
            )
            counts[day.isoformat()] = len(cards)
            day += timedelta(days=1)
        return counts
