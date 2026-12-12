"""Заявки с лендинга: анонимная форма (протокол публичного сайта) и REST-зеркало списка для system."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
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
from core.logging import get_logger
from core.models.lead_request import LeadRequest
from core.pagination import CursorPage

logger = get_logger(__name__)

leads_router = APIRouter(prefix="/api/leads", tags=["leads"])
lead_requests_router = APIRouter(prefix="/api/lead-requests", tags=["lead-requests"])


@leads_router.post("", response_model=LeadCreateResponse)
async def create_lead(body: LeadCreateBody, di: Di) -> LeadCreateResponse:
    """Публичная форма лендинга: строка lead_requests без сессии."""
    _ = di
    lead_request_id = str(uuid.uuid4())
    _ = await LeadRequest.create(
        lead_request_id=lead_request_id,
        contact_name=body.contact_name,
        email=body.email,
        phone=body.phone,
        organization_name=body.organization_name,
        comment=body.comment,
        job_title=body.job_title,
        headcount_range=body.headcount_range,
        interested_products=[product.value for product in body.interested_products],
        created_at=datetime.now(timezone.utc),
        utm_source=body.utm_source,
        utm_medium=body.utm_medium,
        utm_campaign=body.utm_campaign,
        utm_term=body.utm_term,
        utm_content=body.utm_content,
        referer_host=body.referer_host,
        landing_path=body.landing_path,
    )
    logger.info(
        "seo.lead_saved",
        lead_request_id=lead_request_id,
        utm_source=body.utm_source or "",
        utm_medium=body.utm_medium or "",
        utm_campaign=body.utm_campaign or "",
        utm_term=body.utm_term or "",
        utm_content=body.utm_content or "",
        referer_host=body.referer_host or "",
        landing_path=body.landing_path or "",
    )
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
