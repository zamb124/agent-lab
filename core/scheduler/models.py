"""Модели для платформенного scheduler."""

from datetime import datetime, timedelta
from enum import Enum
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from oxyde import Index, Q
from pydantic import Field, model_validator

from core.models import FlexibleBaseModel
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import Instant, TimeZoneName, UTCInput, utcnow


class PlatformScheduleType(str, Enum):
    """Тип расписания в платформенном API."""

    CRON = "cron"
    INTERVAL = "interval"
    ONE_TIME = "one_time"


class ScheduledTaskStatus(str, Enum):
    """Статус scheduled task."""
    PENDING = "pending"
    PAUSED = "paused"
    EXECUTED = "executed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class PlatformScheduleCreateRequest(FlexibleBaseModel):
    """Запрос на создание расписания."""

    target_service: str = Field(..., min_length=1, description="Сервис-назначение task")
    task_name: str = Field(..., min_length=1, description="Полное имя taskiq task")
    queue_name: str | None = Field(default=None, description="Очередь broker (если нужна)")
    schedule_type: PlatformScheduleType = Field(..., description="Тип расписания")
    cron: str | None = Field(default=None, description="Cron expression")
    interval_seconds: int | None = Field(default=None, ge=1, description="Интервал в секундах")
    run_at: UTCInput | None = Field(default=None, description="Время запуска для one-time")
    timezone: TimeZoneName = Field(default="UTC", min_length=1)
    payload: JsonObject = Field(default_factory=dict, description="kwargs для задачи")

    @model_validator(mode="after")
    def validate_schedule_fields(self) -> "PlatformScheduleCreateRequest":
        if self.schedule_type == PlatformScheduleType.CRON:
            if not self.cron:
                raise ValueError("cron is required for schedule_type=cron")
            if len(self.cron.split()) != 5:
                raise ValueError("cron requires five fields")
            return self
        if self.schedule_type == PlatformScheduleType.INTERVAL:
            if self.interval_seconds is None:
                raise ValueError("interval_seconds is required for schedule_type=interval")
            return self
        if self.run_at is None:
            raise ValueError("run_at is required for schedule_type=one_time")
        return self


class PlatformScheduleUpdateStatusRequest(FlexibleBaseModel):
    """Запрос на смену состояния расписания."""

    reason: str | None = Field(default=None, description="Причина операции")


class PlatformScheduleFilter(FlexibleBaseModel):
    """Фильтры списка расписаний."""

    status: ScheduledTaskStatus | None = Field(default=None)
    target_service: str | None = Field(default=None)
    task_name: str | None = Field(default=None)
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class PlatformScheduledTask(PlatformModel):
    """Расписание. Таблица ``scheduler_tasks`` в ``platform_shared``.

    ``__global_model__``: сборка мусора читает ``schedule_id`` всех компаний.
    Методы одной компании фильтруют ``company_id``.
    """

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    schedule_task_id: str = DbField(db_pk=True, max_length=255)

    class Meta:
        is_table: bool = True
        table_name: str = "scheduler_tasks"
        indexes: list[Index] = [
            Index(("company_id", "status")),
            Index(("company_id", "target_service")),
            Index(("company_id", "task_name")),
            Index(("company_id", "next_run_at")),
        ]

    company_id: str = DbField(db_index=True, max_length=255)
    schedule_id: str | None = DbField(default=None, db_index=True, max_length=255)
    target_service: str = DbField(db_index=True, max_length=64)
    task_name: str = DbField(db_index=True, max_length=255)
    queue_name: str | None = DbField(default=None, max_length=128)
    schedule_type: PlatformScheduleType = DbField(db_index=True, max_length=32)
    cron: str | None = DbField(default=None, max_length=128)
    interval_seconds: int | None = DbField(default=None)
    run_at: datetime | None = instant_field(default=None)
    timezone: str = DbField(default="UTC", max_length=64)
    payload: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    status: ScheduledTaskStatus = DbField(default=ScheduledTaskStatus.PENDING, db_index=True, max_length=32)
    created_by_user_id: str | None = DbField(default=None, db_index=True, max_length=255)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)
    last_run_at: datetime | None = instant_field(default=None)
    next_run_at: datetime | None = instant_field(default=None, db_index=True)
    error_message: str | None = DbField(default=None, db_type="TEXT")


    @override
    async def pre_save(self, *, is_create: bool, update_fields: set[str] | None = None) -> None:
        _ = is_create, update_fields
        if self.schedule_task_id == "" or self.company_id == "":
            raise ValueError("schedule_task_id and company_id are required")
        self.updated_at = utcnow()

    @classmethod
    async def upsert_by_schedule_task_id(cls, task: Self) -> Self:
        existing = await cls.by_schedule_task_id(task.company_id, task.schedule_task_id)
        if existing is None:
            return await cls.objects.create(instance=task)
        _ = await task.save()
        return task

    @classmethod
    async def by_schedule_task_id(
        cls, company_id: str, schedule_task_id: str
    ) -> Self | None:
        """Строка компании по schedule_task_id. Нет строки — None. Пустые company_id и schedule_task_id — ValueError."""
        return await cls.objects.filter(
            company_id=_required_schedule_field(company_id, "company_id"),
            schedule_task_id=_required_schedule_field(schedule_task_id, "schedule_task_id"),
        ).get_or_none()

    @classmethod
    async def list_filtered_by_created_at_desc(
        cls, company_id: str, filters: PlatformScheduleFilter
    ) -> list[Self]:
        """Окно расписаний компании по PlatformScheduleFilter, ORDER BY created_at DESC. status, target_service и task_name равные None не фильтруют. limit и offset берутся из filters. Пустой company_id — ValueError."""
        return await (
            cls._filtered_schedule_tasks(company_id, filters)
            .order_by("-created_at")
            .limit(filters.limit)
            .offset(filters.offset)
            .all()
        )

    @classmethod
    async def count_filtered(cls, company_id: str, filters: PlatformScheduleFilter) -> int:
        """Число строк того же фильтра, что list_filtered_by_created_at_desc. status, target_service и task_name равные None не фильтруют. Пустой company_id — ValueError."""
        return await cls._filtered_schedule_tasks(company_id, filters).count()

    @classmethod
    async def schedule_id_set(cls) -> frozenset[str]:
        """Множество schedule_id. None и строка из пробелов пропускаются. Предела нет."""
        rows = await cls.objects.exclude(schedule_id=None).all()
        schedule_ids: list[str] = []
        for row in rows:
            schedule_id = row.schedule_id
            if schedule_id is None or schedule_id.strip() == "":
                continue
            schedule_ids.append(schedule_id)
        return frozenset(schedule_ids)

    @classmethod
    def _current_schedule(cls, task: Self):
        return cls.objects.filter(
            company_id=_required_schedule_field(task.company_id, "company_id"),
            schedule_task_id=_required_schedule_field(task.schedule_task_id, "schedule_task_id"),
            schedule_id=task.schedule_id,
            status=task.status,
        )

    @classmethod
    async def record_dispatch(
        cls, task: Self, sent_at: datetime, *, next_run_at: datetime | None = None,
    ) -> bool:
        """A manual kick records delivery without shifting the periodic clock."""
        query = cls._current_schedule(task).filter(
            Q(last_run_at__isnull=True) | Q(last_run_at__lt=sent_at)
        )
        if next_run_at is None and task.schedule_type != PlatformScheduleType.ONE_TIME:
            return await query.update(last_run_at=sent_at, updated_at=utcnow()) == 1
        return await query.update(last_run_at=sent_at, next_run_at=next_run_at, updated_at=utcnow()) == 1

    @classmethod
    async def refresh_overdue_cron(cls, task: Self, now: datetime, next_run_at: datetime) -> bool:
        return await cls._current_schedule(task).filter(
            Q(next_run_at__isnull=True) | Q(next_run_at__lte=now),
            schedule_type=PlatformScheduleType.CRON,
        ).update(next_run_at=next_run_at, updated_at=utcnow()) == 1

    @classmethod
    async def replace_schedule(cls, current: Self, replacement: Self) -> bool:
        """Publish the new binding without overwriting dispatches or concurrent control operations."""
        return await cls._current_schedule(current).update(
            schedule_id=replacement.schedule_id, queue_name=replacement.queue_name, cron=replacement.cron,
            payload=replacement.payload, next_run_at=replacement.next_run_at, error_message=None, updated_at=utcnow(),
        ) == 1

    @classmethod
    async def change_schedule_status(
        cls, task: Self, status: ScheduledTaskStatus, *,
        schedule_id: str | None = None, next_run_at: datetime | None = None,
        error_message: str | None = None,
    ) -> bool:
        """Switch only the selected binding. Inactive schedules have no future delivery."""
        return await cls._current_schedule(task).update(
            status=status, schedule_id=schedule_id, next_run_at=next_run_at,
            error_message=error_message, updated_at=utcnow(),
        ) == 1

    @classmethod
    async def complete_one_time(cls, company_id: str, schedule_task_id: str) -> bool:
        return await cls.objects.filter(
            company_id=_required_schedule_field(company_id, "company_id"),
            schedule_task_id=_required_schedule_field(schedule_task_id, "schedule_task_id"),
            status=ScheduledTaskStatus.PENDING,
            schedule_type=PlatformScheduleType.ONE_TIME,
        ).update(
            status=ScheduledTaskStatus.EXECUTED, schedule_id=None, next_run_at=None,
            last_run_at=utcnow(), updated_at=utcnow(), error_message=None,
        ) == 1

    @classmethod
    def _filtered_schedule_tasks(cls, company_id: str, filters: PlatformScheduleFilter):
        query = cls.objects.filter(
            company_id=_required_schedule_field(company_id, "company_id")
        )
        if filters.status is not None:
            query = query.filter(status=filters.status)
        if filters.target_service is not None:
            query = query.filter(target_service=filters.target_service)
        if filters.task_name is not None:
            query = query.filter(task_name=filters.task_name)
        return query


def _required_schedule_field(value: str, field_name: str) -> str:
    if value == "":
        raise ValueError(f"{field_name} cannot be empty.")
    return value


class PlatformRedisScheduleSnapshot(FlexibleBaseModel):
    """Снимок расписания из Redis schedule source."""

    schedule_task_id: str
    company_id: str
    schedule_id: str | None = None
    exists_in_redis: bool
    status: ScheduledTaskStatus
    task_name: str
    cron: str | None = None
    cron_offset: str | timedelta | None = None
    interval_seconds: int | None = None
    run_at: Instant | None = None
    taskiq_task_id: str | None = None
    kwargs: JsonObject = Field(default_factory=dict)
    labels: JsonObject = Field(default_factory=dict)
    missing_reason: str | None = None


__all__ = [
    "ScheduledTaskStatus",
    "PlatformScheduleType",
    "PlatformScheduleCreateRequest",
    "PlatformScheduleUpdateStatusRequest",
    "PlatformScheduleFilter",
    "PlatformScheduledTask",
    "PlatformRedisScheduleSnapshot",
]
