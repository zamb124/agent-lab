"""Версии документов большого банка. Страницы выдаются без загрузки всего выпуска."""

import hashlib
from datetime import date, datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw
from pydantic import BaseModel

from apps.networkle.models.memory_contracts import MemoryManifest, MemoryPublishRequest
from apps.networkle.models.memory_feed import MemoryFeed
from apps.networkle.models.memory_release import MemoryRelease
from core.errors.boundary import PlatformConflictError
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.platform_model import PlatformModel, instant_field
from core.types import require_json_object
from core.utils.time import Instant, utcnow


class DocumentIdentityConflict(PlatformConflictError):
    """The source key now points to a different title or issue date."""


class DocumentHit(BaseModel):
    document_id: str
    title: str
    summary: str
    source_url: str
    state: str
    inspected_at: Instant
    excerpt: str
    edition: date | None
    score: float


class MemoryDocument(PlatformModel):
    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "memory_documents"
        indexes: list[Index] = [Index(["publication_id", "source_key", "revision"])]

    document_id: str = DbField(db_pk=True, max_length=240)
    publication_id: str = DbField(max_length=100)
    source_key: str = DbField(max_length=100)
    revision: int
    until_revision: int | None = None
    source_hash: str = DbField(max_length=64)
    source_url: str = DbField(db_type="TEXT")
    title: str = DbField(db_type="TEXT")
    summary: str = DbField(db_type="TEXT")
    state: str = DbField(max_length=160)
    active: bool
    issued: date
    inspected_at: datetime = instant_field(default_factory=utcnow)
    attempted_at: datetime | None = instant_field(default=None)
    edition: date | None = None
    body_sha256: str | None = DbField(default=None, max_length=64)
    trusted: bool = False
    body: str = DbField(db_type="TEXT", default="")

    @classmethod
    async def commit_batch(
        cls,
        *,
        publication_id: str,
        title: str,
        description: str,
        incoming: list[Self],
        feed: MemoryFeed | None = None,
    ) -> tuple[int, int]:
        """Новая версия, закрытие старых строк и сдвиг курсора в одной транзакции."""
        keys = [item.source_key for item in incoming]
        if (
            not keys
            or len(keys) != len(set(keys))
            or any(item.publication_id != publication_id for item in incoming)
        ):
            raise ValueError("Invalid document batch")
        async with atomic(using="networkle"):
            current = await MemoryRelease.first_by_revision_desc(publication_id)
            if current is not None and (
                current.withdrawn
                or current.publisher_id != SYSTEM_COMPANY_ID
                or not current.manifest.get("index_sha256")
            ):
                raise PlatformConflictError("Cannot overwrite this publication")
            heads = {
                item.source_key: item
                for item in await cls.objects.filter(
                    publication_id=publication_id, source_key__in=keys, until_revision__isnull=True
                ).all()
            }
            revision = current.revision + 1 if current else 1
            previous = current.fingerprint() if current else None
            digest = hashlib.sha256((previous or "").encode())
            changed: list[Self] = []
            superseded: list[str] = []
            for item in incoming:
                head = heads.get(item.source_key)
                if head is not None:
                    if item.title != head.title or item.issued != head.issued:
                        raise DocumentIdentityConflict(f"Document identity changed: {item.source_key}")
                    same = (head.source_hash, head.state, head.summary, head.active) == (
                        item.source_hash,
                        item.state,
                        item.summary,
                        item.active,
                    )
                    if same and (
                        not item.body
                        or (item.body_sha256 == head.body_sha256 and item.trusted == head.trusted)
                    ):
                        continue
                    if head.trusted and item.body and not item.trusted:
                        raise PlatformConflictError("Unverified replacement text")
                    if head.edition and item.edition and item.edition < head.edition:
                        raise PlatformConflictError("Source edition went backwards")
                    superseded.append(head.document_id)
                item.revision = revision
                item.document_id = f"{publication_id}/{revision}/{item.source_key}"
                digest.update(
                    item.model_dump_json(exclude={"inspected_at", "attempted_at", "body"}).encode()
                )
                changed.append(item)
            if changed:
                request = MemoryPublishRequest(
                    publication_id=publication_id,
                    title=title,
                    description=description,
                    revision=revision,
                    manifest=MemoryManifest(articles=[], index_sha256=digest.hexdigest()),
                )
                _, created = await MemoryRelease.publish(
                    SYSTEM_COMPANY_ID, request, reconcile=True, previous_sha256=previous
                )
                if not created:
                    raise PlatformConflictError("Indexed publication withdrawn or changed")
                if superseded:
                    _ = await cls.objects.filter(document_id__in=superseded).update(
                        until_revision=revision
                    )
                # Oxyde определяет набор колонок партии по первой записи.
                for has_body in (False, True):
                    group = [item for item in changed if bool(item.body) == has_body]
                    if group:
                        _ = await cls.objects.bulk_create(group)
            if feed is not None:
                # Свежесть подтверждает только повторное наблюдение в реестре.
                _ = await cls.objects.filter(
                    publication_id=publication_id, source_key__in=keys, until_revision__isnull=True
                ).update(inspected_at=utcnow())
                feed.checked_at = utcnow()
                _ = await MemoryFeed.set(feed)
            return (revision if changed else revision - 1), len(changed)

    @classmethod
    async def list_pending_by_attempted_at_asc(cls, publication_id: str, limit: int) -> list[Self]:
        rows = await execute_raw(
            """SELECT * FROM memory_documents WHERE publication_id=$1 AND active
            AND until_revision IS NULL AND (attempted_at IS NULL OR
                 (NOT trusted AND attempted_at < now() - interval '1 day') OR
                 attempted_at < now() - interval '14 days')
            ORDER BY trusted DESC, attempted_at ASC NULLS FIRST, document_id LIMIT $2""",
            [publication_id, limit],
            using="networkle",
        )
        return [cls.model_validate(row) for row in rows]

    @classmethod
    async def mark_attempted(cls, document_id: str) -> None:
        _ = await cls.objects.filter(document_id=document_id).update(attempted_at=utcnow())

    @classmethod
    async def coverage(cls, publication_id: str) -> dict[str, int]:
        rows = await execute_raw(
            """SELECT count(*) AS records,count(*) FILTER(WHERE active) AS active,
            count(*) FILTER(WHERE active AND body_sha256 IS NOT NULL) AS texts,
            count(*) FILTER(WHERE active AND trusted) AS verified
            FROM memory_documents WHERE publication_id=$1 AND until_revision IS NULL""",
            [publication_id],
            using="networkle",
        )
        return {
            str(k): int(str(v)) for k, v in require_json_object(rows[0], "memory.coverage").items()
        }

    @classmethod
    async def search_by_score_desc(
        cls, publication_id: str, revision: int, query: str, limit: int, *,
        article: str | None = None, federal_number: str | None = None,
    ) -> list[DocumentHit]:
        rows = await execute_raw(
            """WITH terms AS (SELECT plainto_tsquery('russian',$3) AS q),
            -- Длинный вопрос часто содержит суммы и обстоятельства из диалога.
            -- Для проверенных актов ищем также по совпадениям в названии.
            names AS MATERIALIZED (
                SELECT document_id, ARRAY(
                    SELECT unnest(tsvector_to_array(to_tsvector('russian', title || ' ' || summary)))
                    INTERSECT SELECT unnest(tsvector_to_array(to_tsvector('russian',left($3, 1500))))
                ) AS matched
                FROM memory_documents
                WHERE publication_id=$1 AND revision <= $2 AND (until_revision IS NULL OR until_revision > $2)
                AND trusted AND active AND inspected_at > now() - interval '7 days'
            ), candidates AS (
                SELECT document_id, q, 0 AS bonus FROM memory_documents CROSS JOIN terms
                WHERE publication_id=$1 AND revision <= $2 AND (until_revision IS NULL OR until_revision > $2)
                AND active AND inspected_at > now() - interval '7 days' AND to_tsvector('russian',title || ' ' || summary ||
                    CASE WHEN trusted THEN ' ' || body ELSE '' END) @@ q
                UNION ALL
                SELECT document_id, plainto_tsquery('russian', array_to_string(matched, ' ')), cardinality(matched)
                FROM names WHERE cardinality(matched) >= 2
            ),
            hits AS MATERIALIZED (
                SELECT d.*, q, ts_rank_cd(to_tsvector('russian', title || ' ' || summary),q)*5 +
                ts_rank_cd(to_tsvector('russian', title || ' ' || summary ||
                CASE WHEN trusted THEN ' ' || body ELSE '' END),q) + bonus AS score
                FROM memory_documents d JOIN (
                    SELECT DISTINCT ON (document_id) document_id, q, bonus FROM candidates
                    ORDER BY document_id, bonus
                ) ranked USING (document_id)
                WHERE $6::text IS NULL OR d.title ~* ('(^|[^0-9])' || $6 || '[-‑–]ФЗ([^а-я]|$)')
                ORDER BY score DESC, issued DESC, document_id LIMIT $4
            ) SELECT document_id,title,summary,source_url,state,inspected_at,score,
                CASE WHEN trusted THEN edition END AS edition,
                CASE WHEN trusted AND $5::text IS NOT NULL THEN
                    CASE WHEN strpos(chr(10) || body, $5) > 0 THEN
                        left(split_part(substr(chr(10) || body, strpos(chr(10) || body, $5) + 1),
                            chr(10) || 'Статья ', 1), 1600)
                    ELSE '' END
                WHEN trusted THEN ts_headline('russian', body, q,
                    'MaxWords=100, MinWords=35, MaxFragments=2, StartSel="", StopSel=""') ELSE '' END AS excerpt
                FROM hits ORDER BY score DESC, issued DESC, document_id""",
            [
                publication_id, revision, query, limit,
                f"\nСтатья {article}. " if article else None, federal_number,
            ],
            using="networkle",
        )
        return [DocumentHit.model_validate(row) for row in rows]
