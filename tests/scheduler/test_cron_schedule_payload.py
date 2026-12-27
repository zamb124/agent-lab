"""Сверка системного cron с хранилищем расписаний и Redis."""

import pytest

from apps.networkle.tasks.task_names import NETWORKLE_REFRESH_MEMORY_BANKS
from apps.scheduler.di import SchedulerDi
from apps.scheduler.main import SYSTEM_SCHEDULER_COMPANY_ID, ensure_cron_schedule
from core.mail.task_names import MAIL_IDLE_SUPERVISOR, MAIL_SYNC_TICK
from core.scheduler.models import PlatformScheduleFilter, ScheduledTaskStatus


@pytest.mark.asyncio
async def test_memory_bank_cron_repairs_payload_without_duplicate_start(
    scheduler_di: SchedulerDi,
) -> None:
    service = scheduler_di.scheduler_service
    owner = SYSTEM_SCHEDULER_COMPANY_ID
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
        await ensure("0 1 * * *")
        (unchanged,) = await service.list(owner, filters)
        assert unchanged.schedule_id == created.schedule_id
        assert unchanged.last_run_at is None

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
    finally:
        _ = await service.cancel(owner, task_id)

@pytest.mark.asyncio
async def test_stack_leaves_mail_sync_to_owning_fixtures(scheduler_di: SchedulerDi) -> None:
    for spec in (MAIL_SYNC_TICK, MAIL_IDLE_SUPERVISOR):
        filters = PlatformScheduleFilter(task_name=spec.name, status=ScheduledTaskStatus.PENDING)
        assert not await scheduler_di.scheduler_service.list(SYSTEM_SCHEDULER_COMPANY_ID, filters)
