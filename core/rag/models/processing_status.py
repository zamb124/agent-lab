"""Статус индексации документа."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import ClassVar
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from core.logging import get_logger
from core.models.platform_model import PlatformModel
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object

logger = get_logger(__name__)


def _in_clause(start: int, values: list[str]) -> tuple[str, list[str]]:
    if not values:
        raise ValueError("IN clause requires at least one value")
    placeholders = ", ".join(f"${start + index}" for index in range(len(values)))
    return placeholders, values


def _status_from_row(row: JsonObject) -> DocumentProcessingStatus:
    raw = row["document_status"]
    if isinstance(raw, str):
        payload = parse_json_object(raw, "document_status")
    else:
        payload = require_json_object(raw, "document_status")
    return DocumentProcessingStatus.model_validate(payload)



class DocumentProcessingStatus(PlatformModel):
    """Статус индексации документа. Таблица ``document_processing_status``."""

    __database_alias__: ClassVar[str | None] = "rag"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "document_processing_status"
        unique_together: list[tuple[str, str]] = [("namespace_id", "document_id")]
        indexes: list[Index] = [
            Index(["namespace_id", "status"]),
        ]

    document_processing_status_id: str = DbField(db_pk=True, max_length=32)
    document_id: str = DbField(max_length=255)
    task_id: str = DbField(db_unique=True, db_index=True, max_length=255)
    namespace_id: str = DbField(db_index=True, max_length=255)
    document_name: str = DbField(max_length=500)
    status: str = DbField(db_index=True, max_length=50)
    created_at: datetime = DbField()
    updated_at: datetime = DbField()
    error_message: str | None = DbField(default=None)
    file_size: int | None = DbField(default=None)
    chunks_count: int | None = DbField(default=None)
    completed_at: datetime | None = DbField(default=None)
    extra_metadata: JsonObject | None = DbField(default=None, db_type="JSONB")
    ttl_seconds: int = DbField(default=864000, db_default="864000")

    @staticmethod
    @asynccontextmanager
    async def index_transaction(namespace_id: str, document_id: str) -> AsyncGenerator[None]:
        """Serialize registration, replacement and removal even before the first status exists."""
        async with atomic(using="rag"):
            _ = await execute_raw(
                "SELECT pg_advisory_xact_lock(hashtext($1), hashtext($2))", [namespace_id, document_id], using="rag",
            )
            yield

    @classmethod
    async def upsert_pending(
        cls,
        document_id: str,
        task_id: str,
        namespace_id: str,
        document_name: str,
        file_size: int | None = None,
        ttl_seconds: int = 864000,
        extra_metadata: JsonObject | None = None,
    ) -> DocumentProcessingStatus:
        """Начать попытку для одной пары пространства и файла с сохранением её счётчика запусков."""
        if ttl_seconds < 0:
            raise ValueError("ttl_seconds cannot be negative")
        now = datetime.now(timezone.utc)
        async with cls.index_transaction(namespace_id, document_id):
            existing = await cls.objects.filter(
                namespace_id=namespace_id, document_id=document_id,
            ).for_update().first()
            metadata: JsonObject = dict(extra_metadata) if extra_metadata is not None else {}
            if existing is not None and existing.extra_metadata is not None:
                metadata = {**existing.extra_metadata, **metadata}
                _ = metadata.pop("indexing_runtime", None)
            row = cls(
                document_processing_status_id=existing.document_processing_status_id if existing else uuid4().hex,
                document_id=document_id, namespace_id=namespace_id, task_id=task_id,
                document_name=document_name, file_size=file_size, status="pending", ttl_seconds=ttl_seconds,
                created_at=existing.created_at if existing else now, updated_at=now,
                extra_metadata=metadata if metadata else None,
            )
            if existing is None:
                row = await cls.objects.create(instance=row)
            else:
                _ = await row.save()
        logger.info("db.document_id.task.pending", document_id=document_id, task=task_id)
        return row

    @classmethod
    async def remove_for_namespace(cls, namespace_id: str, document_id: str) -> int:
        return await cls.objects.filter(namespace_id=namespace_id, document_id=document_id).delete(using="rag")

    @classmethod
    async def lock_attempt(cls, document_id: str, task_id: str) -> DocumentProcessingStatus | None:
        """Inside a RAG transaction, pin the current, non-terminal index attempt."""
        return await cls.objects.filter(
            document_id=document_id, task_id=task_id, status__in=["pending", "processing"],
        ).for_update().first()

    @classmethod
    async def mark_processing(cls, document_id: str, task_id: str) -> bool:
        async with atomic(using="rag"):
            row = await cls.objects.filter(document_id=document_id, task_id=task_id).for_update().first()
            if row is None or row.status not in ("pending", "processing", "failed"):
                return False
            if row.status != "processing":
                row.error_message = None
                row.status = "processing"
                row.updated_at = datetime.now(timezone.utc)
                _ = await row.save()
            return True

    @classmethod
    async def mark_indexing_completed(
        cls,
        document_id: str,
        chunks: int,
        *,
        task_id: str,
        indexing_runtime: JsonObject | None = None,
    ) -> DocumentProcessingStatus | None:
        """Complete only the claimed attempt, once, even on redelivery."""
        now = datetime.now(timezone.utc)
        async with atomic(using="rag"):
            row = await cls.lock_attempt(document_id, task_id)
            if row is None:
                return None
            extra: JsonObject = dict(row.extra_metadata) if row.extra_metadata is not None else {}
            raw_prev_runs = extra.get("indexing_run_count", 0)
            if not isinstance(raw_prev_runs, int) or isinstance(raw_prev_runs, bool):
                raise ValueError("extra_metadata.indexing_run_count must be an integer")
            extra["indexing_run_count"] = raw_prev_runs + 1
            if indexing_runtime is not None:
                extra["indexing_runtime"] = indexing_runtime
            row.chunks_count = chunks
            row.status = "completed"
            row.completed_at = now
            row.updated_at = now
            row.extra_metadata = extra
            _ = await row.save()
        logger.info("db.event", document_id=document_id, chunks=chunks)
        return row

    @classmethod
    async def mark_indexing_failed(cls, document_id: str, error: str, *, task_id: str) -> bool:
        async with atomic(using="rag"):
            row = await cls.lock_attempt(document_id, task_id)
            if row is None:
                return False
            row.status = "failed"
            row.error_message = error if len(error) <= 5000 else error[:4997] + "..."
            row.updated_at = datetime.now(timezone.utc)
            _ = await row.save()
        logger.error("db.event", document_id=document_id, msg=row.error_message)
        return True

    @classmethod
    async def by_task_id(cls, task_id: str) -> DocumentProcessingStatus | None:
        if task_id == "":
            raise ValueError("task_id is required")
        return await cls.objects.filter(task_id=task_id).get_or_none()

    @classmethod
    async def found_by_namespace_and_document_ids(
        cls,
        namespace_id: str,
        document_ids: list[str],
    ) -> dict[str, DocumentProcessingStatus]:
        """Найденные строки namespace по document_id. Пустой список — {}. Чужой namespace и отсутствующие id не входят. Порядка нет. Пустые поля не проверяются."""
        if not document_ids:
            return {}
        rows = await DocumentProcessingStatus.objects.filter(
            namespace_id=namespace_id,
            document_id__in=document_ids,
        ).all()
        return {row.document_id: row for row in rows}

    @classmethod
    async def list_for_namespace_by_updated_at_desc(
        cls,
        namespace_id: str,
        status: list[str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DocumentProcessingStatus]:
        """Строки namespace, ORDER BY updated_at DESC NULLS LAST, не больше limit. status None или [] не фильтрует."""
        params: list[str | int] = [namespace_id]
        status_sql = ""
        if status is not None and status != []:
            placeholders, values = _in_clause(2, status)
            status_sql = f" AND status IN ({placeholders})"
            params.extend(values)
        params.extend([limit, offset])
        rows = await execute_raw(
            f"""
            SELECT row_to_json(document_processing_status) AS document_status
            FROM document_processing_status
            WHERE namespace_id = $1{status_sql}
            ORDER BY updated_at DESC NULLS LAST, document_id
            LIMIT ${len(params) - 1} OFFSET ${len(params)}
            """,
            params,
            using="rag",
        )
        return [_status_from_row(require_json_object(row, "document_status")) for row in rows]

    @classmethod
    async def list_expired_namespace_document_pairs_by_completed_at_then_anchor_at_asc(
        cls,
        *,
        utc_now: datetime,
        limit: int,
        target: tuple[str, str] | None = None,
    ) -> list[tuple[str, str]]:
        """Пары (namespace_id, document_id) с истёкшим TTL. Сначала completed-статусы по completed_at, затем vector_documents без строки статуса. limit < 1 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        namespace_id, document_id = target or (None, None)
        status_rows = await execute_raw(
            """
            SELECT namespace_id, document_id
            FROM document_processing_status
            WHERE status = 'completed'
              AND ($3::text IS NULL OR (namespace_id = $3 AND document_id = $4))
              AND completed_at IS NOT NULL
              AND ttl_seconds > 0
              AND completed_at + (ttl_seconds * interval '1 second') <= $1
            ORDER BY completed_at ASC
            LIMIT $2
            """,
            [utc_now, limit, namespace_id, document_id],
            using="rag",
        )
        from_status = [_namespace_document_pair(row) for row in status_rows]
        remain = limit - len(from_status)
        if remain <= 0:
            return from_status
        vector_rows = await execute_raw(
            """
            WITH per_doc AS (
              SELECT namespace_id,
                     document_id,
                     MIN(created_at) AS anchor_at,
                     MIN((metadata->>'ttl_seconds')::bigint) AS ttl_eff
              FROM vector_documents
              WHERE ($3::text IS NULL OR (namespace_id = $3 AND document_id = $4))
                AND NOT EXISTS (
                SELECT 1 FROM document_processing_status
                WHERE document_processing_status.document_id = vector_documents.document_id
                  AND document_processing_status.namespace_id = vector_documents.namespace_id
              )
              GROUP BY namespace_id, document_id
            )
            SELECT namespace_id, document_id
            FROM per_doc
            WHERE ttl_eff > 0
              AND ttl_eff IS NOT NULL
              AND anchor_at + (ttl_eff * interval '1 second') <= $1
            ORDER BY anchor_at ASC
            LIMIT $2
            """,
            [utc_now, remain, namespace_id, document_id],
            using="rag",
        )
        return [*from_status, *[_namespace_document_pair(row) for row in vector_rows]]


def _namespace_document_pair(row: JsonValue) -> tuple[str, str]:
    parsed = require_json_object(row, "expired_document")
    namespace_id = parsed["namespace_id"]
    document_id = parsed["document_id"]
    if not isinstance(namespace_id, str) or not isinstance(document_id, str):
        raise TypeError("expired document pair must be strings")
    return namespace_id, document_id
