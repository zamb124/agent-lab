"""Сверка системного cron с хранилищем расписаний и Redis."""

from datetime import timedelta

import pytest

from apps.networkle.tasks.task_names import NETWORKLE_REFRESH_MEMORY_BANKS
from apps.scheduler.bootstrap import ensure_cron_schedule
from apps.scheduler.di import SchedulerDi
from core.mail.task_names import MAIL_IDLE_SUPERVISOR, MAIL_SYNC_TICK
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.scheduler.models import PlatformScheduledTask, PlatformScheduleFilter, ScheduledTaskStatus
from core.utils.time import utcnow


@pytest.mark.asyncio
async def test_memory_bank_cron_repairs_payload_without_duplicate_start(
    scheduler_di: SchedulerDi,
) -> None:
    service = scheduler_di.scheduler_service
    owner = SYSTEM_COMPANY_ID
    name = NETWORKLE_REFRESH_MEMORY_BANKS.name
    filters = PlatformScheduleFilter(task_name=name, status=ScheduledTaskStatus.PENDING)
    assert not await service.list(owner, filters)

    async def ensure(cron: str) -> None:
        await ensure_cron_schedule(
            target_service="networkle",
            scheduler_service=service,
            config_enabled=True,
            task_name=name,
            cron=cron,
            log_label="Memory banks",
        )

    # Не запускаем внешний сбор при создании тестового расписания.
    await ensure("0 1 * * *")
    (created,) = await service.list(owner, filters)
    task_id = created.schedule_task_id
    try:
        assert created.queue_name == "networkle"
        assert created.target_service == "networkle"
        created.next_run_at = utcnow() - timedelta(days=60)
        _ = await PlatformScheduledTask.upsert_by_schedule_task_id(created)
        await ensure("0 1 * * *")
        (unchanged,) = await service.list(owner, filters)
        assert unchanged.schedule_id == created.schedule_id
        assert unchanged.last_run_at is None
        stored = await PlatformScheduledTask.by_schedule_task_id(owner, task_id)
        assert stored is not None and stored.next_run_at is not None and stored.next_run_at > utcnow()

        _ = await service.reconcile_cron(owner, task_id, cron="0 1 * * *", payload={"stale": True})
        await ensure("0 2 * * *")
        (repaired,) = await service.list(owner, filters)
        assert repaired.schedule_task_id == task_id
        assert repaired.cron == "0 2 * * *"
        assert repaired.last_run_at is None
        assert repaired.payload == {"company_id": owner, "schedule_task_id": task_id}
        snapshot = await service.get_redis_snapshot(owner, task_id)
        assert snapshot.exists_in_redis
        assert snapshot.cron == repaired.cron
        assert snapshot.kwargs == repaired.payload
        paused = await service.pause(owner, task_id)
        assert paused.schedule_id is None and paused.next_run_at is None
        assert not await PlatformScheduledTask.record_dispatch(repaired, utcnow())
        resumed = await service.resume(owner, task_id)
        assert resumed.schedule_id and resumed.schedule_id != repaired.schedule_id
        assert resumed.next_run_at is not None
    finally:
        cancelled = await service.cancel(owner, task_id)
        assert cancelled.schedule_id is None and cancelled.next_run_at is None

@pytest.mark.asyncio
async def test_stack_leaves_mail_sync_to_owning_fixtures(scheduler_di: SchedulerDi) -> None:
    for spec in (MAIL_SYNC_TICK, MAIL_IDLE_SUPERVISOR):
        filters = PlatformScheduleFilter(task_name=spec.name, status=ScheduledTaskStatus.PENDING)
        assert not await scheduler_di.scheduler_service.list(SYSTEM_COMPANY_ID, filters)
