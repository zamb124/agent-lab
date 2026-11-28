"""Periodic Redis inventory metrics for Grafana."""

from __future__ import annotations

from apps.idle.di import Di
from apps.idle.tasks.task_names import TASK_REDIS_INVENTORY_TICK
from core.tasks import platform_task


@platform_task(TASK_REDIS_INVENTORY_TICK)
async def redis_inventory_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, int | float | bool]:
    _ = schedule_task_id, company_id
    result = await di.redis_inventory_service.run_tick()
    return {
        "domain_dbsize": result.domain_db.dbsize,
        "broker_dbsize": result.broker_db.dbsize,
        "domain_no_ttl_total": result.domain_db.no_ttl_total,
        "broker_no_ttl_total": result.broker_db.no_ttl_total,
        "duration_ms": result.duration_ms,
    }
