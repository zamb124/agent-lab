"""Открытая форма обращения и закрытая очередь для администраторов system."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from apps.frontend.api.public_session_security import enforce_public_session_issue_rate_limit
from apps.frontend.di import Di
from apps.frontend.models.account_deletion_request import (
    AccountDeletionBody,
    AccountDeletionReceipt,
    AccountDeletionRequest,
)
from apps.frontend.realtime.account_deletion_operations import (
    CloseDeletionRequest,
    DeletionRequestsListPayload,
    op_deletion_requests_close,
    op_deletion_requests_list,
)
from core.context import require_context
from core.pagination import OffsetPage

router = APIRouter(prefix="/api", tags=["account-deletion"])


@router.post("/public/account-deletion", status_code=202)
async def request_account_deletion(
    request: Request, body: AccountDeletionBody, di: Di
) -> AccountDeletionReceipt:
    await enforce_public_session_issue_rate_limit(
        redis_client=di.redis_client,
        request=request,
        scope="account-deletion",
        client_hourly_limit=5,
        client_daily_limit=10,
        scope_daily_limit=500,
    )
    await AccountDeletionRequest.submit(body.email)
    return AccountDeletionReceipt(accepted=True)


@router.get("/deletion-requests")
async def list_deletion_requests(
    di: Di,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[AccountDeletionRequest]:
    response.headers["Cache-Control"] = "private, no-store"
    return await op_deletion_requests_list(
        DeletionRequestsListPayload(limit=limit, offset=offset), user=require_context().user, di=di
    )


@router.post("/deletion-requests/close", status_code=204)
async def close_deletion_request(body: CloseDeletionRequest, di: Di) -> None:
    await op_deletion_requests_close(body, user=require_context().user, di=di)
