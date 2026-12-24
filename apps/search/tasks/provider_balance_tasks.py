"""Scheduled platform search account snapshots."""

from apps.search.di import Di
from apps.search.services.provider_balances import company_search_accounts, search_sources
from apps.search.tasks.task_names import (
    TASK_REFRESH_COMPANY_SEARCH_BALANCES,
    TASK_REFRESH_SEARCH_BALANCES,
)
from core.provider_balances import balance_company
from core.tasks import platform_task
from core.types import JsonObject


@platform_task(TASK_REFRESH_SEARCH_BALANCES)
async def refresh_search_balances(company_id: str, schedule_task_id: str, *, di: Di) -> JsonObject:
    count = await di.provider_balance_store.scheduled_refresh(
        "search", search_sources(di.search_integration), company_id, schedule_task_id,
    )
    return {"measured": count}


@platform_task(TASK_REFRESH_COMPANY_SEARCH_BALANCES)
async def refresh_company_search_balances(company_id: str, user_id: str, *, di: Di) -> JsonObject:
    company = await balance_company(di.authz_service, company_id, user_id)
    if not company:
        return {"measured": 0}
    accounts = company_search_accounts(company)
    return {"measured": await di.provider_balance_store.refresh_company(company, "search", accounts)}
