"""Scheduled platform ai account snapshots."""

from apps.idle.di import Di
from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.provider_balances import ai_sources, company_ai_accounts
from core.ai.router_network import scoped_proxy
from core.ai.task_names import TASK_REFRESH_AI_BALANCES, TASK_REFRESH_COMPANY_AI_BALANCES
from core.provider_balances import balance_company
from core.request_scope import CompanyScope
from core.tasks import platform_task
from core.types import JsonObject


@platform_task(TASK_REFRESH_AI_BALANCES)
async def refresh_ai_balances(company_id: str, schedule_task_id: str, *, di: Di) -> JsonObject:
    count = await di.provider_balance_store.scheduled_refresh(
        "ai", ai_sources(di.llm, await scoped_proxy(di.proxy)), company_id, schedule_task_id,
    )
    return {"measured": count}


@platform_task(TASK_REFRESH_COMPANY_AI_BALANCES)
async def refresh_company_ai_balances(company_id: str, user_id: str, *, di: Di) -> JsonObject:
    company = await balance_company(di.authz_service, company_id, user_id)
    if not company:
        return {"measured": 0}
    accounts = company_ai_accounts(
        CompanyAIProviders.from_metadata(company.metadata), CompanyScope(company_id=company_id, user_id=user_id),
        await scoped_proxy(di.proxy, company_id),
    )
    return {"measured": await di.provider_balance_store.refresh_company(company, "ai", accounts)}
