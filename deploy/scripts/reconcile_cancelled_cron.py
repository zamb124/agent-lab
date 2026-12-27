"""Reconcile named, cancelled system cron schedules in a scheduler pod. Dry run by default."""

import argparse
import asyncio

from core.config import get_settings
from core.db.oxyde_runtime import close_oxyde_databases, init_oxyde_databases
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.scheduler.models import PlatformScheduledTask, PlatformScheduleType, ScheduledTaskStatus
from core.scheduler.source import get_schedule_source


async def reconcile(names: set[str], *, apply: bool) -> None:
    source = get_schedule_source(get_settings().tasks.broker_url)
    await source.startup()
    referenced = await PlatformScheduledTask.schedule_id_set()
    matched = 0
    for task in await source.get_schedules():
        if task.task_name not in names or not task.cron or task.schedule_id in referenced:
            continue
        key = task.kwargs.get("schedule_task_id")
        if task.kwargs.get("company_id") != SYSTEM_COMPANY_ID or not isinstance(key, str):
            continue
        row = await PlatformScheduledTask.by_schedule_task_id(SYSTEM_COMPANY_ID, key)
        if (row is None or row.schedule_id is not None or row.created_by_user_id is not None
                or row.task_name != task.task_name or row.status != ScheduledTaskStatus.CANCELLED
                or row.schedule_type != PlatformScheduleType.CRON):
            continue
        if apply:
            await source.delete_schedule(task.schedule_id)
        matched += 1
        print("removed" if apply else "candidate", task.task_name)
    print("matched", matched)


async def main(names: set[str], *, apply: bool) -> None:
    settings = get_settings()
    url = settings.database.shared_url
    if not url:
        raise RuntimeError("database.shared_url is required")
    await init_oxyde_databases(default_url=url, shared_url=url)
    try:
        await reconcile(names, apply=apply)
    finally:
        await close_oxyde_databases()


class _Arguments(argparse.Namespace):
    names: tuple[str, ...] | list[str] = ()
    apply: bool = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("names", nargs="+")
    _ = parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(namespace=_Arguments())
    asyncio.run(main(set(args.names), apply=args.apply))
