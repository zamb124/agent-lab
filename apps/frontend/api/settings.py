"""REST-зеркало команд `frontend/company_settings/*`."""

from fastapi import APIRouter, Response

from apps.frontend.di import Di
from apps.frontend.models import (
    CompanySettingsResponse,
    CompanySettingsUpdate,
    CompanySettingsUpdateResponse,
)
from apps.frontend.realtime.company_operations import (
    op_company_settings_get,
    op_company_settings_update,
    op_provider_balances_list,
)
from core.context import require_context
from core.provider_balances import ProviderBalances
from core.websocket import EmptyPayload

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/provider-balances", response_model=ProviderBalances)
async def list_provider_balances(response: Response, di: Di) -> ProviderBalances:
    response.headers["Cache-Control"] = "private, no-store"
    return await op_provider_balances_list(EmptyPayload(), user=require_context().user, di=di)


@router.get("/company", response_model=CompanySettingsResponse)
async def get_company_settings(di: Di) -> CompanySettingsResponse:
    return await op_company_settings_get(
        EmptyPayload(), user=require_context().user, di=di
    )


@router.patch("/company", response_model=CompanySettingsUpdateResponse)
async def update_company_settings(
    update: CompanySettingsUpdate,
    di: Di,
) -> CompanySettingsUpdateResponse:
    return await op_company_settings_update(update, user=require_context().user, di=di)
