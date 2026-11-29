"""File retention purge and backfill ticks (idle queue)."""

from __future__ import annotations

from apps.idle.di import Di
from apps.idle.tasks.task_names import (
    TASK_FILE_RETENTION_BACKFILL_TICK,
    TASK_FILE_RETENTION_PURGE_TICK,
)
from core.logging import get_logger
from core.tasks import platform_task

logger = get_logger(__name__)


@platform_task(TASK_FILE_RETENTION_PURGE_TICK)
async def file_retention_purge_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, int | list[str]]:
    result = await di.file_purge_service.purge_expired_batch()
    logger.info(
        "idle.file_retention_purge_tick",
        purged=result.purged_count,
        failed=len(result.failed_file_ids),
        schedule_task_id=schedule_task_id,
        company_id=company_id,
    )
    return {
        "purged_count": result.purged_count,
        "failed_count": len(result.failed_file_ids),
    }


@platform_task(TASK_FILE_RETENTION_BACKFILL_TICK)
async def file_retention_backfill_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, int]:
    backfill = di.file_retention_backfill_service
    result = await backfill.backfill_batch(limit=backfill.backfill_batch_size)
    logger.info(
        "idle.file_retention_backfill_tick",
        scanned=result.scanned,
        updated=result.updated,
        skipped=result.skipped,
        schedule_task_id=schedule_task_id,
        company_id=company_id,
    )
    return {
        "scanned": result.scanned,
        "updated": result.updated,
        "skipped": result.skipped,
    }
