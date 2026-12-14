"""Первый и последующие выпуски системных банков проходят через одну задачу."""

from apps.crm.di import Di
from apps.crm.tasks.task_names import CRM_REFRESH_MEMORY_BANKS
from core.tasks import platform_task
from core.types import JsonObject


@platform_task(CRM_REFRESH_MEMORY_BANKS)
async def crm_refresh_memory_banks(
    schedule_task_id: str, company_id: str, *, di: Di
) -> JsonObject:
    return await di.memory_bank_service.refresh(company_id, schedule_task_id)
