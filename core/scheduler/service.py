"""Сервис платформенного scheduler."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import TypeAlias
from uuid import uuid4
from zoneinfo import ZoneInfo

from croniter import croniter
from taskiq.abc.broker import AsyncBroker
from taskiq.kicker import AsyncKicker
from taskiq.scheduler.scheduled_task import CronSpec

from core.scheduler.models import (
    PlatformRedisScheduleSnapshot,
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.scheduler.source import get_schedule_source
from core.tasks.log_labels import build_log_labels
from core.tasks.registry import get_task_spec
from core.types import JsonObject

BrokerForQueue: TypeAlias = Callable[[str], AsyncBroker]


class SchedulerService:
    """Бизнес-логика scheduler control-plane."""

    def __init__(
        self,
        redis_url: str,
        broker_for_queue: BrokerForQueue,
    ) -> None:
        self._redis_url: str = redis_url
        self._broker_for_queue: BrokerForQueue = broker_for_queue

    @staticmethod
    def _status_value(status: ScheduledTaskStatus | str) -> str:
        return status.value if isinstance(status, ScheduledTaskStatus) else str(status)

    def _calculate_next_run_at(
        self,
        task: PlatformScheduledTask,
        *,
        base_time_utc: datetime | None = None,
    ) -> datetime | None:
        now_utc = base_time_utc or datetime.now(timezone.utc)
        if task.schedule_type == PlatformScheduleType.ONE_TIME:
            return task.run_at
        if task.schedule_type == PlatformScheduleType.INTERVAL:
            if task.interval_seconds is None:
                raise ValueError("interval_seconds is required for schedule_type=interval")
            return now_utc + timedelta(seconds=task.interval_seconds)
        if task.schedule_type == PlatformScheduleType.CRON:
            if not task.cron:
                raise ValueError("cron is required for schedule_type=cron")
            now_in_task_tz = now_utc.astimezone(ZoneInfo(task.timezone))
            return croniter(task.cron, now_in_task_tz).get_next(datetime).astimezone(timezone.utc)
        raise ValueError(f"unsupported schedule_type: {task.schedule_type}")

    def _enrich_next_run_at(self, task: PlatformScheduledTask) -> PlatformScheduledTask:
        if task.status != ScheduledTaskStatus.PENDING:
            return task
        if task.next_run_at is not None:
            return task
        if task.schedule_type not in (PlatformScheduleType.CRON, PlatformScheduleType.INTERVAL):
            return task
        task.next_run_at = self._calculate_next_run_at(task)
        return task

    @staticmethod
    def _interval_seconds_from_taskiq(interval: int | timedelta | None) -> int | None:
        if interval is None:
            return None
        if isinstance(interval, timedelta):
            return int(interval.total_seconds())
        return interval

    @staticmethod
    def _build_task_labels(task: PlatformScheduledTask) -> dict[str, str]:
        if not task.queue_name:
            raise ValueError(f"queue_name is required for scheduled task: {task.task_name}")
        return {"queue_name": task.queue_name}

    @staticmethod
    def _canonical_payload(
        payload: JsonObject,
        *,
        company_id: str,
        schedule_task_id: str,
    ) -> JsonObject:
        canonical_payload = dict(payload)
        canonical_payload["schedule_task_id"] = schedule_task_id
        canonical_payload["company_id"] = company_id
        return canonical_payload

    async def _create_schedule(self, task: PlatformScheduledTask) -> str:
        source = get_schedule_source(self._redis_url)
        await source.startup()
        queue_name = task.queue_name
        if not queue_name:
            raise ValueError(f"queue_name is required for scheduled task: {task.task_name}")
        labels = {"queue_name": queue_name}
        broker = self._broker_for_queue(queue_name)
        kicker: AsyncKicker[..., str] = AsyncKicker(
            task_name=task.task_name,
            broker=broker,
            labels=labels,
        )

        if task.schedule_type == PlatformScheduleType.CRON:
            if not task.cron:
                raise ValueError("cron is required for schedule_type=cron")
            minutes, hours, days, months, weekdays = task.cron.split()
            spec = CronSpec(
                minutes=minutes,
                hours=hours,
                days=days,
                months=months,
                weekdays=weekdays,
                offset=task.timezone,
            )
            schedule = await kicker.schedule_by_cron(source, spec, **task.payload)
            return schedule.schedule_id

        if task.schedule_type == PlatformScheduleType.INTERVAL:
            if task.interval_seconds is None:
                raise ValueError("interval_seconds is required for schedule_type=interval")
            schedule = await kicker.schedule_by_interval(
                source,
                timedelta(seconds=task.interval_seconds),
                **task.payload,
            )
            return schedule.schedule_id

        if task.run_at is None:
            raise ValueError("run_at is required for schedule_type=one_time")
        schedule = await kicker.schedule_by_time(source, task.run_at, **task.payload)
        return schedule.schedule_id

    async def create(
        self,
        company_id: str,
        user_id: str | None,
        request: PlatformScheduleCreateRequest,
    ) -> PlatformScheduledTask:
        now = datetime.now(timezone.utc)
        schedule_task_id = str(uuid4())
        task = PlatformScheduledTask(
            schedule_task_id=schedule_task_id,
            company_id=company_id,
            target_service=request.target_service,
            task_name=request.task_name,
            queue_name=request.queue_name,
            schedule_type=request.schedule_type,
            cron=request.cron,
            interval_seconds=request.interval_seconds,
            run_at=request.run_at,
            timezone=request.timezone,
            payload=self._canonical_payload(
                request.payload,
                company_id=company_id,
                schedule_task_id=schedule_task_id,
            ),
            status=ScheduledTaskStatus.PENDING,
            created_by_user_id=user_id,
            created_at=now,
            updated_at=now,
            next_run_at=None,
        )
        task.next_run_at = self._calculate_next_run_at(task, base_time_utc=now)
        task.schedule_id = await self._create_schedule(task)
        return await PlatformScheduledTask.upsert_by_schedule_task_id(task)

    async def reconcile_payload(
        self,
        company_id: str,
        schedule_task_id: str,
        payload: JsonObject,
        *,
        recreate_schedule: bool = False,
    ) -> PlatformScheduledTask:
        task = await self.get(company_id=company_id, schedule_task_id=schedule_task_id)
        if task.status not in (ScheduledTaskStatus.PENDING, ScheduledTaskStatus.PAUSED):
            raise ValueError(
                f"cannot reconcile task payload with status={self._status_value(task.status)}"
            )

        canonical_payload = self._canonical_payload(
            payload,
            company_id=company_id,
            schedule_task_id=schedule_task_id,
        )
        if task.payload == canonical_payload and not recreate_schedule:
            return task

        if task.schedule_id:
            source = get_schedule_source(self._redis_url)
            await source.startup()
            _ = await source.delete_schedule(task.schedule_id)
            task.schedule_id = None

        task.payload = canonical_payload
        task.updated_at = datetime.now(timezone.utc)
        task.error_message = None
        if task.status == ScheduledTaskStatus.PENDING:
            task.schedule_id = await self._create_schedule(task)
            task.next_run_at = self._calculate_next_run_at(task)
        return await PlatformScheduledTask.upsert_by_schedule_task_id(task)

    async def reconcile_cron(
        self,
        company_id: str,
        schedule_task_id: str,
        *,
        cron: str,
        payload: JsonObject,
        recreate_schedule: bool = False,
    ) -> PlatformScheduledTask:
        task = await self.get(company_id=company_id, schedule_task_id=schedule_task_id)
        if task.status not in (ScheduledTaskStatus.PENDING, ScheduledTaskStatus.PAUSED):
            raise ValueError(
                f"cannot reconcile task cron with status={self._status_value(task.status)}"
            )

        canonical_payload = self._canonical_payload(
            payload,
            company_id=company_id,
            schedule_task_id=schedule_task_id,
        )
        if task.cron == cron and task.payload == canonical_payload and not recreate_schedule:
            return task

        if task.schedule_id:
            source = get_schedule_source(self._redis_url)
            await source.startup()
            _ = await source.delete_schedule(task.schedule_id)
            task.schedule_id = None

        task.cron = cron
        task.payload = canonical_payload
        if not task.queue_name:
            task.queue_name = get_task_spec(task.task_name).queue
        task.updated_at = datetime.now(timezone.utc)
        task.error_message = None
        if task.status == ScheduledTaskStatus.PENDING:
            task.schedule_id = await self._create_schedule(task)
            task.next_run_at = self._calculate_next_run_at(task)
        return await PlatformScheduledTask.upsert_by_schedule_task_id(task)

    async def get(self, company_id: str, schedule_task_id: str) -> PlatformScheduledTask:
        task = await PlatformScheduledTask.by_schedule_task_id(
            company_id=company_id, schedule_task_id=schedule_task_id
        )
        if task is None:
            raise ValueError(f"schedule task not found: {schedule_task_id}")
        return self._enrich_next_run_at(task)

    async def get_redis_snapshot(self, company_id: str, schedule_task_id: str) -> PlatformRedisScheduleSnapshot:
        task = await self.get(company_id=company_id, schedule_task_id=schedule_task_id)
        if task.schedule_id is None:
            return PlatformRedisScheduleSnapshot(
                schedule_task_id=task.schedule_task_id,
                company_id=task.company_id,
                schedule_id=None,
                exists_in_redis=False,
                status=task.status,
                task_name=task.task_name,
                missing_reason="schedule_id is null",
            )

        source = get_schedule_source(self._redis_url)
        await source.startup()
        schedules = await source.get_schedules()
        matched = [item for item in schedules if item.schedule_id == task.schedule_id]
        if len(matched) == 0:
            return PlatformRedisScheduleSnapshot(
                schedule_task_id=task.schedule_task_id,
                company_id=task.company_id,
                schedule_id=task.schedule_id,
                exists_in_redis=False,
                status=task.status,
                task_name=task.task_name,
                missing_reason="schedule_id not found in redis source",
            )
        if len(matched) > 1:
            raise ValueError(f"duplicate schedule_id in redis source: {task.schedule_id}")

        redis_schedule = matched[0]
        return PlatformRedisScheduleSnapshot(
            schedule_task_id=task.schedule_task_id,
            company_id=task.company_id,
            schedule_id=task.schedule_id,
            exists_in_redis=True,
            status=task.status,
            task_name=redis_schedule.task_name,
            cron=redis_schedule.cron,
            cron_offset=redis_schedule.cron_offset,
            interval_seconds=self._interval_seconds_from_taskiq(redis_schedule.interval),
            run_at=redis_schedule.time,
            taskiq_task_id=redis_schedule.task_id,
            kwargs=redis_schedule.kwargs,
            labels=redis_schedule.labels,
            missing_reason=None,
        )

    async def list(self, company_id: str, filters: PlatformScheduleFilter) -> list[PlatformScheduledTask]:
        tasks = await PlatformScheduledTask.list_filtered_by_created_at_desc(
            company_id=company_id, filters=filters
        )
        return [self._enrich_next_run_at(task) for task in tasks]

    async def pause(self, company_id: str, schedule_task_id: str) -> PlatformScheduledTask:
        task = await self.get(company_id, schedule_task_id)
        if task.status != ScheduledTaskStatus.PENDING:
            raise ValueError(f"task status must be pending, got {self._status_value(task.status)}")
        if not task.schedule_id:
            raise ValueError(f"schedule_id is required for task {schedule_task_id}")
        source = get_schedule_source(self._redis_url)
        await source.startup()
        _ = await source.delete_schedule(task.schedule_id)
        _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
            status=ScheduledTaskStatus.PAUSED,
            schedule_id=None,
        )
        return await self.get(company_id, schedule_task_id)

    async def resume(self, company_id: str, schedule_task_id: str) -> PlatformScheduledTask:
        task = await self.get(company_id, schedule_task_id)
        if task.status != ScheduledTaskStatus.PAUSED:
            raise ValueError(f"task status must be paused, got {self._status_value(task.status)}")
        schedule_id = await self._create_schedule(task)
        next_run_at = self._calculate_next_run_at(task)
        _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
            status=ScheduledTaskStatus.PENDING,
            schedule_id=schedule_id,
            next_run_at=next_run_at,
            error_message=None,
        )
        return await self.get(company_id, schedule_task_id)

    async def cancel(self, company_id: str, schedule_task_id: str) -> PlatformScheduledTask:
        task = await self.get(company_id, schedule_task_id)
        if task.status not in (ScheduledTaskStatus.PENDING, ScheduledTaskStatus.PAUSED):
            raise ValueError(f"cannot cancel task with status={self._status_value(task.status)}")
        if task.schedule_id:
            source = get_schedule_source(self._redis_url)
            await source.startup()
            _ = await source.delete_schedule(task.schedule_id)
        _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
            status=ScheduledTaskStatus.CANCELLED,
            schedule_id=None,
        )
        return await self.get(company_id, schedule_task_id)

    async def run_now(self, company_id: str, schedule_task_id: str) -> PlatformScheduledTask:
        task = await self.get(company_id, schedule_task_id)
        if task.status not in (ScheduledTaskStatus.PENDING, ScheduledTaskStatus.PAUSED):
            raise ValueError(f"cannot run-now task with status={self._status_value(task.status)}")
        queue_name = task.queue_name
        if not queue_name:
            raise ValueError(f"queue_name is required for scheduled task: {task.task_name}")
        labels = {"queue_name": queue_name}
        broker = self._broker_for_queue(queue_name)
        labels.update(build_log_labels(background_kind="sched"))
        kicker: AsyncKicker[..., str] = AsyncKicker(
            task_name=task.task_name,
            broker=broker,
            labels=labels,
        )
        _ = await kicker.kiq(**task.payload)
        next_run_at = task.next_run_at
        if task.schedule_type in (PlatformScheduleType.CRON, PlatformScheduleType.INTERVAL):
            next_run_at = self._calculate_next_run_at(task)
        _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
            status=task.status,
            last_run_at=datetime.now(timezone.utc),
            next_run_at=next_run_at,
            error_message=None,
        )
        return await self.get(company_id, schedule_task_id)

    async def mark_failed(self, company_id: str, schedule_task_id: str, error_message: str) -> None:
        _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
            status=ScheduledTaskStatus.FAILED,
            error_message=error_message,
        )
