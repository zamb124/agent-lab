"""Заявки с лендинга: анонимная форма (протокол публичного сайта) и REST-зеркало списка для system."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from apps.frontend.di import Di
from apps.frontend.models import LeadCreateBody, LeadCreateResponse
from apps.frontend.realtime.leads_operations import (
    LEAD_REQUEST_PAGE_MAX_LIMIT,
    LeadRequestsListPayload,
    op_lead_requests_list,
)
from core.context import require_context
from core.identity.legal_access import require_release
from core.logging import get_logger
from core.models.lead_request import LeadRequest
from core.pagination import CursorPage
from core.utils.time import utcnow

logger = get_logger(__name__)

leads_router = APIRouter(prefix="/api/leads", tags=["leads"])
lead_requests_router = APIRouter(prefix="/api/lead-requests", tags=["lead-requests"])


@leads_router.post("", response_model=LeadCreateResponse)
async def create_lead(body: LeadCreateBody, di: Di) -> LeadCreateResponse:
    """Публичная форма лендинга: строка lead_requests без сессии."""
    _ = await require_release(require_context().host)
    attribution = await di.cookie_consent_service.permits_analytics(
        body.cookie_consent_id, host=require_context().host,
    )
    lead_request_id = str(uuid.uuid4())
    _ = await LeadRequest.create(
        lead_request_id=lead_request_id,
        contact_name=body.contact_name,
        email=body.email,
        phone=body.phone,
        organization_name=body.organization_name,
        comment=body.comment,
        job_title=body.job_title,
        headcount_range=body.headcount_range or "",
        interested_products=[product.value for product in body.interested_products],
        created_at=utcnow(),
        utm_source=body.utm_source if attribution else None,
        utm_medium=body.utm_medium if attribution else None,
        utm_campaign=body.utm_campaign if attribution else None,
        utm_term=body.utm_term if attribution else None,
        utm_content=body.utm_content if attribution else None,
        referer_host=body.referer_host if attribution else None,
        landing_path=body.landing_path if attribution else None,
    )
    logger.info("seo.lead_saved", lead_request_id=lead_request_id)
    return LeadCreateResponse(
        message="Заявка принята. Мы свяжемся с вами в ближайшее время.",
        lead_request_id=lead_request_id,
    )


@lead_requests_router.get("", response_model=CursorPage[LeadRequest])
async def list_lead_requests(
    di: Di,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=LEAD_REQUEST_PAGE_MAX_LIMIT)] = 50,
) -> CursorPage[LeadRequest]:
    return await op_lead_requests_list(
        LeadRequestsListPayload(cursor=cursor, limit=limit), user=require_context().user, di=di
    )
