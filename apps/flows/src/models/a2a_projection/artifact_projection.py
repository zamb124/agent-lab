"""Таблица проекции A2A."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from a2a.types import TaskArtifactUpdateEvent
from oxyde import Field as DbField
from oxyde import Index

from apps.flows.src.models.a2a_projection.contracts import (
    A2ATaskProjectionMismatchError,
    read_projection_rows,
)
from core.a2a import (
    ArtifactAccumulator,
    artifact_from_json_dict,
    artifact_payload_hash,
    artifact_to_json_dict,
)
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow


class A2AArtifactProjection(PlatformModel):
    """Материализованный Artifact. Таблица ``a2a_artifact_projections``."""

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "a2a_artifact_projections"
        unique_together: list[tuple[str, str]] = [
            ("task_id", "artifact_id"),
            ("task_id", "ordinal"),
        ]
        indexes: list[Index] = [
            Index(["company_id", "task_id"]),
        ]

    artifact_projection_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    task_id: str = DbField()
    artifact_id: str = DbField()
    ordinal: int = DbField(ge=0)
    artifact_json: JsonObject = DbField(db_type="JSONB")
    latest_sequence: int = DbField(ge=0)
    payload_hash: str = DbField()
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    revision: int = DbField(default=1, ge=1)
    is_closed: bool = DbField(default=False)

    @classmethod
    async def apply_event(cls, company_id: str, event: TaskArtifactUpdateEvent, sequence: int) -> None:
        """The caller holds the task lock. Only this artifact can change."""
        key = event.artifact.artifact_id
        rows = await read_projection_rows(
            cls,
            """SELECT row_to_json(a)::text AS document FROM a2a_artifact_projections a
               WHERE company_id = $1 AND task_id = $2 AND artifact_id = $3""",
            [company_id, event.task_id, key],
        )
        existing = rows[0] if rows else None
        previous = artifact_from_json_dict(existing.artifact_json) if existing else None
        if existing and previous and (
            existing.latest_sequence >= sequence or artifact_payload_hash(previous) != existing.payload_hash
        ):
            raise A2ATaskProjectionMismatchError("Invalid stored artifact revision")
        materialized = ArtifactAccumulator.apply_delta(
            event, previous=previous, closed=existing.is_closed if existing else False,
        )
        now = utcnow()
        payload = artifact_to_json_dict(materialized)
        digest = artifact_payload_hash(materialized)
        if existing is None:
            ordinal = await cls.objects.filter(company_id=company_id, task_id=event.task_id).count()
            _ = await cls.objects.create(instance=cls(
                artifact_projection_id=f"{event.task_id}:{key}", company_id=company_id, task_id=event.task_id,
                artifact_id=key, ordinal=ordinal, artifact_json=payload, is_closed=event.last_chunk,
                latest_sequence=sequence, payload_hash=digest, created_at=now, updated_at=now,
            ))
        else:
            existing.artifact_json = payload
            existing.revision += 1
            existing.is_closed = event.last_chunk
            existing.latest_sequence = sequence
            existing.payload_hash = digest
            existing.updated_at = now
            _ = await existing.save()
