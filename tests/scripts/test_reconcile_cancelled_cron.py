"""Cancelled rows may leave both a schedule and a pointer in the Redis cron list."""

from taskiq.scheduler.scheduled_task import ScheduledTask

from core.config import get_settings
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.scheduler.models import PlatformScheduledTask, PlatformScheduleType, ScheduledTaskStatus
from core.scheduler.source import get_schedule_source
from deploy.scripts.reconcile_cancelled_cron import reconcile


async def test_cancelled_system_cron_only(unique_id: str) -> None:
    source = get_schedule_source(get_settings().tasks.broker_url)
    name = f"retired_{unique_id}"
    row = PlatformScheduledTask(
        schedule_task_id=unique_id, company_id=SYSTEM_COMPANY_ID, target_service="networkle",
        task_name=name, schedule_type=PlatformScheduleType.CRON, status=ScheduledTaskStatus.CANCELLED,
    )
    task = ScheduledTask(
        task_name=name, labels={}, args=[], schedule_id=unique_id, cron="1 1 1 1 *",
        kwargs={"schedule_task_id": unique_id, "company_id": SYSTEM_COMPANY_ID},
    )

    async def exists() -> bool:
        return any(entry.schedule_id == unique_id for entry in await source.get_schedules())

    _ = await PlatformScheduledTask.set(row)
    try:
        await source.add_schedule(task)
        await reconcile({name}, apply=False)
        await reconcile({"another"}, apply=True)
        assert await exists()
        await reconcile({name}, apply=True)
        assert not await exists()
        await reconcile({name}, apply=True)
    finally:
        await source.delete_schedule(unique_id)
        _ = await row.delete()
