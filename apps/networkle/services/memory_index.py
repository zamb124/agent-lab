"""Индексируемые источники публичного банка. Сетевой ввод выполняется вне транзакций."""

import asyncio
import gzip
import hashlib
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2
from pydantic import Field

from apps.networkle.models.memory_document import DocumentIdentityConflict, MemoryDocument
from apps.networkle.models.memory_feed import MemoryFeed
from apps.networkle.models.memory_release import MemoryRelease
from core.clients.pravo import PravoClient, PravoClientError
from core.clients.pravo_catalog import (
    PravoRecord,
    catalog_records,
    extract_edition,
    register_cards,
    register_text,
)
from core.logging import get_logger
from core.models import StrictBaseModel
from core.types import JsonObject
from core.utils.time import utcnow

logger = get_logger(__name__)


class MemoryIndexPlan(StrictBaseModel):
    publication_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,99}$")
    title: str
    description: str
    bases: list[str] = Field(min_length=1)
    registers: list[str] = Field(default_factory=list)
    registers_per_batch: int = Field(default=3, ge=1, le=10)
    records: list[PravoRecord] = Field(default_factory=list)
    originals: dict[str, str] = Field(default_factory=dict)
    pages_per_batch: int = Field(default=6, ge=2, le=30)
    texts_per_batch: int = Field(default=12, ge=1, le=50)

    def document(self, record: PravoRecord) -> MemoryDocument:
        if record.baseid not in self.bases:
            raise ValueError("Unexpected legislation base")
        return MemoryDocument(
            publication_id=self.publication_id,
            document_id="",
            revision=0,
            source_key=record.key,
            source_hash=record.hash,
            source_url=PravoClient.legislation_document_api_url(record.hash),
            title=record.adoption,
            summary=record.name or record.description or "",
            issued=record.issued,
            state=record.state or "Статус неизвестен",
            active=record.active
            and record.issued <= utcnow().astimezone(ZoneInfo("Europe/Moscow")).date(),
        )

    @staticmethod
    def attach(document: MemoryDocument, raw: bytes, trusted: bool) -> None:
        today = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date()
        edition, digest, body = extract_edition(raw, document.title, document.issued, today)
        document.body_sha256 = digest
        document.body = body
        document.edition = edition
        document.attempted_at = utcnow()
        document.trusted = trusted and not (
            document.state == "Действует с изменениями" and edition == document.issued
        )

    def snapshot(self, directory: Path) -> list[MemoryDocument]:
        documents = [self.document(record) for record in self.records]
        if self.originals.keys() - {row.source_hash for row in documents if row.active}:
            raise ValueError("Original is not associated with an active record")
        for row in documents:
            pin = self.originals.get(row.source_hash)
            if pin is not None:
                raw = gzip.decompress((directory / f"{row.source_hash}.html.gz").read_bytes())
                if hashlib.sha256(raw).hexdigest() != pin:
                    raise PravoClientError("Damaged original legislation text")
                self.attach(row, raw, True)
        return documents

    async def commit(
        self, documents: list[MemoryDocument], feed: MemoryFeed | None = None
    ) -> tuple[int, int]:
        return await MemoryDocument.commit_batch(
            publication_id=self.publication_id,
            title=self.title,
            description=self.description,
            incoming=documents,
            feed=feed,
        )

    async def scan(self, client: PravoClient, base: str) -> int:
        feed_id = f"{self.publication_id}/{base}"
        feed = await MemoryFeed.get(feed_id) or MemoryFeed(feed_id=feed_id)
        changed = 0
        # В начале каждой партии проверяем свежие документы независимо от глубины обхода.
        pages = [1, *range(max(feed.page, 2), max(feed.page, 2) + self.pages_per_batch - 1)]
        for page in pages:
            records = catalog_records(await client.catalog_page(page=page, bpas=base), base, page)
            if not records:
                # ИПС возвращает только wording за последней страницей. Перепроверяем границу.
                confirmed = catalog_records(
                    await client.catalog_page(page=page, bpas=base), base, page
                )
                if confirmed:
                    raise PravoClientError("Unstable legislation page boundary")
                feed.page = 1
                feed.cycles += 1
                feed.checked_at = utcnow()
                _ = await MemoryFeed.set(feed)
                break
            if page >= feed.page:
                feed.page = page + 1
            if len(records) < 200:
                feed.page = 1
                feed.cycles += 1
            _, count = await self.commit([self.document(row) for row in records], feed)
            changed += count
            if len(records) < 200:
                break
        logger.info(
            "networkle.memory_bank.catalog_page",
            bank=self.publication_id,
            base=base,
            next_page=feed.page,
            cycles=feed.cycles,
            changed=changed,
        )
        return changed

    async def scan_register(self, client: PravoClient, base: str) -> int:
        today = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date()
        feed_id = f"{self.publication_id}/{base}"
        feed = await MemoryFeed.get(feed_id) or MemoryFeed(feed_id=feed_id)
        changed = 0
        for page in (1, max(feed.page, 2)):
            raw = await client.register_page(base, page, today)
            cards = await asyncio.to_thread(register_cards, raw, page)
            documents = [
                MemoryDocument(
                    publication_id=self.publication_id,
                    document_id="",
                    revision=0,
                    source_key=f"{base}-{card.number}",
                    title=card.title,
                    issued=card.issued,
                    state=card.state,
                    summary=card.summary,
                    active=card.issued <= today
                    and card.state in {"Действует без изменений", "Действует с изменениями"},
                    source_url=f"http://pravo.gov.ru/proxy/ips/?docbody=&nd={card.number}",
                    source_hash=hashlib.sha256(card.model_dump_json().encode()).hexdigest(),
                )
                for card in cards
            ]
            if page >= feed.page:
                feed.page = page + 1
            if len(cards) < 20:
                feed.page = 1
                feed.cycles += 1
            _, count = await self.commit(documents, feed)
            changed += count
            if len(cards) < 20:
                break
        return changed

    async def scan_registers(self, client: PravoClient) -> int:
        if not self.registers:
            return 0
        feed_id = f"{self.publication_id}/registers"
        cursor = await MemoryFeed.get(feed_id) or MemoryFeed(feed_id=feed_id)
        changed = 0
        for _iteration in range(min(self.registers_per_batch, len(self.registers))):
            base = self.registers[(cursor.page - 1) % len(self.registers)]
            try:
                async with asyncio.timeout(50):
                    changed += await self.scan_register(client, base)
            except (TimeoutError, httpx2.HTTPError, PravoClientError, ValueError, DocumentIdentityConflict) as exc:
                logger.warning("networkle.memory_bank.register_pending", base=base, reason=str(exc)[:180])
            cursor.page = cursor.page % len(self.registers) + 1
            cursor.checked_at = utcnow()
            _ = await MemoryFeed.set(cursor)
        return changed

    async def read_texts(self, client: PravoClient) -> int:
        batch = await MemoryDocument.list_pending_by_attempted_at_asc(
            self.publication_id, self.texts_per_batch
        )
        texts: list[MemoryDocument] = []
        secure = True
        for document in batch:
            try:
                base, number = document.source_key.split("-", 1)
                if base in self.registers:
                    raw = await client.register_text(number)
                    document.body = await asyncio.to_thread(register_text, raw, document.summary)
                    document.body_sha256 = hashlib.sha256(raw).hexdigest()
                    document.attempted_at = utcnow()
                    # Документ через HTTP без удостоверенной даты редакции остаётся в закрытой части.
                    document.trusted = False
                    texts.append(document)
                    continue
                url = PravoClient.legislation_document_api_url(document.source_hash)
                raw = b""
                if secure:
                    try:
                        async with asyncio.timeout(6):
                            raw = await client.read_code(url.replace("http://", "https://", 1))
                    except TimeoutError, httpx2.HTTPError:
                        secure = False
                if not secure:
                    raw = await client.read_code(url)
                if not raw:
                    raise PravoClientError("Document body unavailable")
                previous_digest = document.body_sha256
                was_trusted = document.trusted
                await asyncio.to_thread(self.attach, document, raw, secure)
                if was_trusted and not secure:
                    if document.body_sha256 != previous_digest:
                        raise PravoClientError("Changed source requires verification")
                    continue
                texts.append(document)
            except (TimeoutError, httpx2.HTTPError, PravoClientError, ValueError) as exc:
                logger.warning(
                    "networkle.memory_bank.text_pending",
                    document=document.source_key,
                    reason=type(exc).__name__,
                )
            finally:
                await MemoryDocument.mark_attempted(document.document_id)
        if not texts:
            return 0
        _, changed = await self.commit(texts)
        return changed

    async def refresh(self, client: PravoClient, directory: Path) -> JsonObject:
        previous = await MemoryRelease.first_by_revision_desc(self.publication_id)
        if previous is not None and previous.withdrawn:
            return {"withdrawn": True, "revision": previous.revision}
        if previous is None and self.records:
            documents = await asyncio.to_thread(self.snapshot, directory)
            revision, count = await self.commit(documents)
            logger.info(
                "networkle.memory_bank.index_installed",
                bank=self.publication_id,
                revision=revision,
                records=count,
            )
        changed = 0
        failures: list[Exception] = []
        for base in self.bases:
            try:
                changed += await self.scan(client, base)
            except Exception as exc:
                failures.append(exc)
        changed += await self.scan_registers(client)
        changed += await self.read_texts(client)
        if failures:
            raise ExceptionGroup("Incomplete catalog scan", failures)
        current = await MemoryRelease.first_by_revision_desc(self.publication_id)
        if current is None:
            raise PravoClientError("No legislation catalog published")
        stats = await MemoryDocument.coverage(self.publication_id)
        return {"revision": current.revision, "changed": changed, **stats}
