"""GC orphan platform_schedules keys in TaskIQ broker Redis."""

from __future__ import annotations

from apps.idle.di import Di
from apps.idle.tasks.task_names import TASK_PLATFORM_SCHEDULES_GC_TICK
from core.config import get_settings
from core.logging import get_logger
from core.tasks import platform_task

logger = get_logger(__name__)


@platform_task(TASK_PLATFORM_SCHEDULES_GC_TICK)
async def platform_schedules_gc_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, int | list[str]]:
    _ = schedule_task_id, company_id
    settings = get_settings()
    if settings.database.shared_url is None or settings.database.shared_url == "":
        raise ValueError("database.shared_url is required for platform_schedules_gc_tick")

    result = await di.platform_schedules_gc_service.run_gc(dry_run=False)

    logger.info(
        "idle.platform_schedules_gc_tick",
        scanned=result.scanned_keys,
        deleted=result.deleted_orphans,
    )
    return {
        "scanned_keys": result.scanned_keys,
        "deleted_orphans": result.deleted_orphans,
        "orphan_samples": list(result.orphan_samples),
    }
