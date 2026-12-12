"""Internal endpoints: init компании для idle_worker (signed context headers)."""

from fastapi import APIRouter

from apps.sync.di import Di
from apps.sync.realtime.operations import (
    SyncCompanyInitPayload,
    SyncCompanyInitResponse,
    op_sync_company_init,
)
from core.context import require_context

router = APIRouter(prefix="/internal/company", tags=["sync-internal"])


@router.post("/init", response_model=SyncCompanyInitResponse)
async def init_company(body: SyncCompanyInitPayload, di: Di) -> SyncCompanyInitResponse:
    return await op_sync_company_init(
        body,
        user=require_context().user,
        di=di,
    )
