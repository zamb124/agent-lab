"""Сверка редакционных выпусков и закрытого журнала поступлений."""

from datetime import date, timedelta
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from apps.crm.models.memory_contracts import MemoryPublishRequest
from apps.crm.models.memory_release import MemoryRelease
from apps.crm.models.memory_source_day import MemorySourceDay
from core.authz.errors import AuthzDenied
from core.clients.pravo_publications import PravoPublicationClient, PravoSource
from core.config.models import DatabaseConfig
from core.db.advisory_lock import try_session_advisory_lock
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
    sources: list[PravoSource] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        if (self.release.revision > 1) != (self.previous_sha256 is not None):
            raise ValueError("A new revision requires the previous release fingerprint")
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


class MemoryBankService:
    def __init__(self, database: DatabaseConfig) -> None:
        self._crm_url = database.crm_url

    async def refresh(self, company_id: str, schedule_task_id: str) -> JsonObject:
        if company_id != SYSTEM_COMPANY_ID:
            raise AuthzDenied("Only the system company can refresh public banks")
        async with try_session_advisory_lock(self._crm_url, "crm.memory_banks") as acquired:
            if not acquired:
                return {"status": "busy"}
            paths = sorted(_BANKS.glob("*.json"))
            if not paths:
                raise ValueError("Missing memory bank definitions")
            client = PravoPublicationClient(require_brand_resolver())
            results: JsonObject = {}
            failures: list[Exception] = []
            discover = False
            for path in paths:
                try:
                    plan = MemoryBankPlan.load(path)
                    discover = discover or bool(plan.sources)
                    for source in plan.sources:
                        await client.verify(source)
                    row, created = await MemoryRelease.publish(
                        company_id, plan.release, reconcile=True, previous_sha256=plan.previous_sha256
                    )
                    results[path.stem] = {
                        "revision": row.revision,
                        "created": created,
                        "withdrawn": row.withdrawn,
                        "sha256": row.fingerprint(),
                    }
                except Exception as exc:
                    logger.exception("crm.memory_bank.refresh_failed", bank=path.stem)
                    failures.append(exc)
            days: JsonObject = {}
            if discover:
                try:
                    yesterday = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date() - timedelta(days=1)
                    days = await self._discover(client, yesterday)
                except Exception as exc:
                    logger.exception("crm.memory_bank.discovery_failed")
                    failures.append(exc)
            logger.info(
                "crm.memory_bank.refresh", schedule_task_id=schedule_task_id,
                banks=results, days=days, failures=len(failures),
            )
            if failures:
                raise ExceptionGroup("Memory bank refresh incomplete", failures)
            return {"banks": results, "days": days}

    async def _discover(self, client: PravoPublicationClient, through: date) -> JsonObject:
        """Повторяем последний день и догоняем пропуски строго по порядку."""
        source = "publication.pravo.gov.ru"
        latest = await MemorySourceDay.first_by_day_desc(source)
        day = through if latest is None else latest.day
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
                raise ValueError(f"Previously collected publications changed on {day}")
            _ = await MemorySourceDay.set(
                MemorySourceDay(snapshot_id=key, source=source, day=day, catalog=catalog)
            )
            counts[day.isoformat()] = len(cards)
            day += timedelta(days=1)
        return counts
