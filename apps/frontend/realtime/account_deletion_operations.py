"""Только сотрудники с административным доступом к system обрабатывают очередь."""

from pydantic import Field

from apps.frontend.di import Di
from apps.frontend.models.account_deletion_request import AccountDeletionRequest
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.request_scope import require_system_admin


class DeletionRequestsListPayload(StrictBaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class CloseDeletionRequest(StrictBaseModel):
    request_id: str = Field(min_length=1, max_length=36)


async def op_deletion_requests_list(
    payload: DeletionRequestsListPayload, *, user: User, di: Di
) -> OffsetPage[AccountDeletionRequest]:
    _ = user
    _ = await require_system_admin(di.authz_service)
    return OffsetPage(
        items=await AccountDeletionRequest.pending_by_created_at_and_request_id_asc(
            limit=payload.limit, offset=payload.offset,
        ),
        total=await AccountDeletionRequest.count_all(),
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_deletion_requests_close(payload: CloseDeletionRequest, *, user: User, di: Di) -> None:
    """Закрыть обработанное обращение, убрав контакт из очереди. Аккаунт не затрагивается."""
    _ = user
    _ = await require_system_admin(di.authz_service)
    _ = await AccountDeletionRequest.delete_by_id(payload.request_id)
