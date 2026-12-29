"""Таблица проекции A2A."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic

from apps.flows.src.models.a2a_projection.contracts import (
    ARTIFACT_UPDATE_KIND,
    STATUS_UPDATE_KIND,
    A2ATaskRepositoryError,
    read_projection_rows,
)
from core.a2a import (
    artifact_update_from_json_dict,
    status_update_from_json_dict,
)
from core.a2a.task_projection import TaskProjectionEvent
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow


class A2ATaskEvent(PlatformModel):
    """Событие доставки Task. Таблица ``a2a_task_event_dedup``."""

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "a2a_task_event_dedup"
        unique_together: list[tuple[str, str]] = [
            ("task_id", "event_identity"),
            ("task_id", "sequence"),
        ]
        indexes: list[Index] = [
            Index(["company_id", "task_id", "sequence"]),
            Index(["published_at", "created_at"]),
        ]

    task_event_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    task_id: str = DbField()
    event_identity: str = DbField()
    sequence: int = DbField(ge=0)
    event_kind: str = DbField()
    event_json: JsonObject = DbField(db_type="JSONB")
    source_fingerprint: str = DbField()
    created_at: datetime = instant_field()
    published_at: datetime | None = instant_field(default=None)
    publish_lease_until: datetime | None = instant_field(default=None)

    @classmethod
    async def reserve_pending_events_by_created_at_asc(cls, *, limit: int) -> list[Self]:
        """Lease missed publications in order. Never hold a row lock across Redis I/O."""
        if limit <= 0:
            raise A2ATaskRepositoryError("unpublished event limit must be positive")
        return await read_projection_rows(
            cls,
            """
            WITH due AS (
                SELECT task_event_id FROM a2a_task_event_dedup
                WHERE published_at IS NULL AND created_at < now() - interval '15 seconds'
                  AND (publish_lease_until IS NULL OR publish_lease_until < now())
                ORDER BY created_at, task_id, sequence LIMIT $1 FOR UPDATE SKIP LOCKED
            ), leased AS (
                UPDATE a2a_task_event_dedup e SET publish_lease_until = now() + interval '30 seconds'
                FROM due WHERE e.task_event_id = due.task_event_id RETURNING e.*
            )
            SELECT row_to_json(leased)::text AS document FROM leased ORDER BY created_at, task_id, sequence
            """,
            [limit],
        )

    @classmethod
    async def list_for_task_by_sequence_asc(
        cls, *, company_id: str, task_id: str, after_sequence: int = -1,
    ) -> list[Self]:
        """Read the ordered ledger, including the initial snapshot unless resuming."""
        return await read_projection_rows(
            cls,
            """SELECT row_to_json(e)::text AS document FROM a2a_task_event_dedup e
               WHERE company_id = $1 AND task_id = $2 AND sequence > $3 ORDER BY sequence""",
            [company_id, task_id, after_sequence],
        )

    @classmethod
    async def find_by_event_identity(cls, task_id: str, event_identity: str) -> Self | None:
        rows = await read_projection_rows(
            cls,
            """SELECT row_to_json(e)::text AS document FROM a2a_task_event_dedup e
               WHERE task_id = $1 AND event_identity = $2""",
            [task_id, event_identity],
        )
        return rows[0] if rows else None

    @classmethod
    async def mark_published_by_event_identity(
        cls,
        *,
        company_id: str,
        task_id: str,
        event_identity: str,
    ) -> None:
        """Неопубликованная строка получает published_at. Нет строки — A2ATaskRepositoryError. Уже опубликованная не меняется."""
        async with atomic(using="flows"):
            updated_rows = await cls.objects.filter(
                company_id=company_id,
                task_id=task_id,
                event_identity=event_identity,
                published_at=None,
            ).update(returning=False, using="flows", published_at=utcnow(), publish_lease_until=None)
            if updated_rows != 1:
                existing = await cls.objects.filter(
                    company_id=company_id,
                    task_id=task_id,
                    event_identity=event_identity,
                ).first()
                if existing is None:
                    raise A2ATaskRepositoryError(
                        f"Unknown A2A event identity: {event_identity!r}"
                    )


def event_from_row(row: A2ATaskEvent) -> TaskProjectionEvent:
    payload = require_json_object(row.event_json, "A2ATaskEvent.event_json")
    if row.event_kind == ARTIFACT_UPDATE_KIND:
        return artifact_update_from_json_dict(payload)
    if row.event_kind == STATUS_UPDATE_KIND:
        return status_update_from_json_dict(payload)
    raise A2ATaskRepositoryError(
        f"Unsupported A2A task event kind: {row.event_kind!r}"
    )
