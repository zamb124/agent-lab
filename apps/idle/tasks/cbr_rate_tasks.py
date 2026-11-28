"""Съём курса USD/RUB с ЦБ. Расписание — scheduler, не цикл в каждом процессе."""

from __future__ import annotations

from apps.idle.di import Di
from apps.idle.tasks.task_names import TASK_CBR_RATE_REFRESH
from core.billing.cbr_rate_provider import store_usd_rub_rate
from core.logging import get_logger
from core.tasks import platform_task

logger = get_logger(__name__)


@platform_task(TASK_CBR_RATE_REFRESH)
async def cbr_rate_refresh(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, float]:
    _ = schedule_task_id, company_id, di
    stored = await store_usd_rub_rate()
    logger.info(
        "idle.cbr_rate_refresh",
        rate=stored.rate,
        effective_on=stored.effective_on.isoformat(),
    )
    return {"rate": stored.rate}
