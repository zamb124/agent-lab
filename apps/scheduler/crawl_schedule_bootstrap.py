"""Idempotent crawl cron schedules in platform scheduler."""

from __future__ import annotations

from apps.scheduler.bootstrap import ensure_cron_schedule
from apps.search.tasks.task_names import (
    CRAWL_ORCHESTRATOR_TICK,
    CRAWL_RECLAIM_STALE_FETCHING,
)
from core.scheduler import SchedulerService

CRAWL_ORCHESTRATOR_BACKUP_CRON = "0 * * * *"
CRAWL_RECLAIM_STALE_FETCHING_CRON = "*/15 * * * *"
CRAWL_ORCHESTRATOR_DEFAULT_PROFILE_ID = "runet_platform"


async def ensure_search_crawl_schedules(*, scheduler_service: SchedulerService) -> None:
    await ensure_cron_schedule(
        target_service="search",
        config_enabled=True,
        scheduler_service=scheduler_service,
        task_name=CRAWL_ORCHESTRATOR_TICK.name,
        cron=CRAWL_ORCHESTRATOR_BACKUP_CRON,
        payload={"crawl_profile_id": CRAWL_ORCHESTRATOR_DEFAULT_PROFILE_ID},
        log_label="Search crawl orchestrator",
        pending_match=lambda task: (
            task.payload.get("crawl_profile_id") == CRAWL_ORCHESTRATOR_DEFAULT_PROFILE_ID
        ),
    )
    await ensure_cron_schedule(
        target_service="search",
        config_enabled=True,
        scheduler_service=scheduler_service,
        task_name=CRAWL_RECLAIM_STALE_FETCHING.name,
        cron=CRAWL_RECLAIM_STALE_FETCHING_CRON,
        payload={},
        log_label="Search crawl reclaim",
    )
