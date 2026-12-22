"""Первый и последующие выпуски системных банков проходят через одну задачу."""

from apps.networkle.di import Di
from apps.networkle.tasks.task_names import NETWORKLE_REFRESH_MEMORY_BANKS
from core.tasks import platform_task
from core.types import JsonObject


@platform_task(NETWORKLE_REFRESH_MEMORY_BANKS)
async def networkle_refresh_memory_banks(schedule_task_id: str, company_id: str, *, di: Di) -> JsonObject:
    return await di.memory_bank_service.refresh(company_id, schedule_task_id)
