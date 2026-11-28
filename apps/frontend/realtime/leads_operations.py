"""Команда списка заявок с лендинга (только компания system).

Сама форма заявки — анонимный `POST /frontend/api/leads` (`apps/frontend/api/leads.py`), не команда.
"""

from __future__ import annotations

from pydantic import Field

from apps.frontend.di import Di
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.models.lead_request import LeadRequest
from core.pagination import CursorPage
from core.request_scope import require_system_admin
from core.websocket import raise_invalid

LEAD_REQUEST_PAGE_MAX_LIMIT = 200


class LeadRequestsListPayload(StrictBaseModel):
    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=LEAD_REQUEST_PAGE_MAX_LIMIT)


async def op_lead_requests_list(
    payload: LeadRequestsListPayload, *, user: User, di: Di
) -> CursorPage[LeadRequest]:
    _ = user
    _ = await require_system_admin(di.authz_service)
    try:
        return await LeadRequest.cursor_page_by_created_at_desc(
            limit=payload.limit,
            cursor=payload.cursor,
        )
    except ValueError as exc:
        raise_invalid(exc)
