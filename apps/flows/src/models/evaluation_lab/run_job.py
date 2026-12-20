"""Таблица evaluation lab: run_job.py."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index
from oxyde.exceptions import IntegrityError

from apps.flows.src.models.evaluation_lab.contracts import (
    EvaluationRunJobState,
)
from core.models.platform_model import CompanyScopedModel, instant_field
from core.types import JsonObject


class EvaluationRunJob(CompanyScopedModel):
    """Очередь запуска прогона. Таблица ``evaluation_run_jobs``."""

    __database_alias__: ClassVar[str | None] = "flows"

    class Meta:
        is_table: bool = True
        table_name: str = "evaluation_run_jobs"
        unique_together: list[tuple[str, str]] = [
            ("company_id", "run_id"),
            ("company_id", "taskiq_task_id"),
        ]
        indexes: list[Index] = [
            Index(["company_id", "state", "created_at"]),
        ]

    run_job_id: str = DbField(db_pk=True)
    run_id: str = DbField()
    taskiq_task_id: str = DbField()
    state: EvaluationRunJobState = DbField()
    context_data: JsonObject = DbField(db_type="JSONB")
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    company_id: str = DbField(default="", db_index=True)
    trace_context: JsonObject | None = DbField(default=None, db_type="JSONB")
    error: str | None = DbField(default=None, db_type="TEXT")
    enqueued_at: datetime | None = instant_field(default=None)

    @classmethod
    async def any_for_run(cls, run_id: str) -> Self | None:
        """Первая попавшаяся задача запуска. Порядка нет. Несколько строк — какая именно, не задано. Нет строки — None. Пустой run_id — ValueError."""
        if run_id == "":
            raise ValueError("run_id is required")
        return await cls.objects.filter(run_id=run_id).first()

    @classmethod
    async def list_pending_by_created_at_and_run_job_id_asc(cls, limit: int) -> list[Self]:
        """Задачи в PENDING, ORDER BY created_at, run_job_id ASC, не больше limit. limit < 1 — ValueError limit must be positive."""
        if limit < 1:
            raise ValueError("limit must be positive")
        return await (
            cls.objects.filter(state=EvaluationRunJobState.PENDING)
            .order_by("created_at", "run_job_id")
            .limit(limit)
            .all()
        )

    @classmethod
    async def insert_for_run(cls, job: Self) -> Self:
        if job.run_id == "":
            raise ValueError("run_id is required")
        existing = await cls.any_for_run(job.run_id)
        if existing is not None:
            return existing
        try:
            _ = await cls.set(job)
        except IntegrityError:
            stored = await cls.any_for_run(job.run_id)
            if stored is None:
                raise
            return stored
        return job
