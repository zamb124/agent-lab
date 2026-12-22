"""Внутренний init компании: тонкая REST-обвязка `op_networkle_company_init`."""

from fastapi import APIRouter

from apps.networkle.di import Di
from apps.networkle.realtime.operations import (
    NetworkleCompanyInitPayload,
    NetworkleCompanyInitResponse,
    op_networkle_company_init,
)
from core.context import require_context

router = APIRouter(prefix="/internal/company", tags=["NetWorkle Company"])


@router.post("/init", response_model=NetworkleCompanyInitResponse)
async def init_company(
    body: NetworkleCompanyInitPayload,
    di: Di,
) -> NetworkleCompanyInitResponse:
    return await op_networkle_company_init(
        body,
        user=require_context().user,
        di=di,
    )
