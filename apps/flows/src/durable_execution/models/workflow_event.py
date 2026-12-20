"""Таблица durable execution."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index

from apps.flows.src.durable_execution.models.contracts import (
    WorkflowEventType,
)
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject


class WorkflowEvent(PlatformModel):
    """Событие истории выполнения. Таблица ``workflow_events``."""

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "workflow_events"
        unique_together: list[tuple[str, str, str, str]] = [
            ("company_id", "session_id", "execution_branch_id", "sequence"),
        ]
        indexes: list[Index] = [
            Index(["company_id", "session_id", "sequence"]),
            Index(["execution_branch_id", "sequence"]),
            Index(["event_type"]),
        ]

    event_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    session_id: str = DbField()
    execution_branch_id: str = DbField()
    sequence: int = DbField(ge=1)
    event_type: WorkflowEventType = DbField()
    payload: JsonObject = DbField(db_type="JSONB")
    state_delta: str = DbField(db_type="TEXT")
    next_state_hash: str = DbField()
    created_at: datetime = instant_field()
    schema_version: int = DbField(default=1)
    prev_state_hash: str | None = DbField(default=None)
    causation_id: str | None = DbField(default=None)
    correlation_id: str | None = DbField(default=None)

    @classmethod
    async def list_after_through_sequence_asc(
        cls,
        *,
        company_id: str,
        session_id: str,
        execution_branch_id: str,
        after_sequence: int,
        through_sequence: int,
    ) -> list[Self]:
        """События ветки с sequence в (after_sequence, through_sequence], ORDER BY sequence ASC. Предела нет."""
        return await (
            cls.objects.filter(
                company_id=company_id,
                session_id=session_id,
                execution_branch_id=execution_branch_id,
                sequence__gt=after_sequence,
                sequence__lte=through_sequence,
            )
            .order_by("sequence")
            .all()
        )
