"""Только сотрудники с административным доступом к system обрабатывают очередь."""

from typing import Literal, Self

from oxyde import atomic
from pydantic import Field, StrictBool, model_validator

from apps.frontend.di import Di
from apps.frontend.models.account_deletion_request import AccountDeletionRequest
from core.context import require_context
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.models import StrictBaseModel
from core.models.identity_models import LegalRecord, User
from core.pagination import OffsetPage
from core.platform_brand.resolver import resolve_brand_domain
from core.request_scope import require_system_admin
from core.utils.time import format_instant


class DeletionRequestsListPayload(StrictBaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class CloseDeletionRequest(StrictBaseModel):
    request_id: str = Field(min_length=1, max_length=36)
    resolution: Literal["erased", "partially_retained", "not_verified", "withdrawn", "no_account"]
    identity_verified: StrictBool
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    response_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    retention_basis_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def check_resolution(self) -> Self:
        if self.resolution in ("erased", "partially_retained", "withdrawn") and not self.identity_verified:
            raise ValueError("Verified identity required")
        if self.resolution == "not_verified" and self.identity_verified:
            raise ValueError("Identity result contradicts decision")
        if (self.resolution == "partially_retained") != (self.retention_basis_sha256 is not None):
            raise ValueError("Attach the grounds for the retained records")
        return self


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
    _ = await require_system_admin(di.authz_service)
    async with atomic(using="shared"):
        pending = await AccountDeletionRequest.lock(payload.request_id)
        event_id = f"request-closed:{payload.request_id}"
        decision = payload.model_dump(mode="json", exclude={"request_id"})
        if pending is None:
            closed = await LegalRecord.get(event_id)
            if closed is None:
                raise PlatformNotFoundError("Request not found")
            if closed.actor_id != user.user_id or closed.verified_data()["decision"] != decision:
                raise PlatformConflictError("Request already closed with a different decision")
            return
        _ = await LegalRecord.append(
            record_id=event_id, actor_id=user.user_id,
            subject_id=payload.request_id, purpose="request_closed",
            host=resolve_brand_domain(require_context().host),
            data={"requested_at": format_instant(pending.created_at), "decision": decision},
        )
        _ = await AccountDeletionRequest.delete_by_id(payload.request_id)
