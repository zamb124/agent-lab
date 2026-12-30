"""REST-зеркало команд `frontend/companies/*`; `GET /me` даёт core-роутер `core/api/companies.py`."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from apps.frontend.di import Di
from apps.frontend.realtime.agreement_operations import (
    DocumentPage,
    OfferRequest,
    op_agreement_archive,
    op_agreement_offer,
    op_agreement_pdf,
    op_contract_copy,
)
from apps.frontend.realtime.companies_operations import (
    CompanyCreated,
    CompanyCreatePayload,
    CompanySlugCheckPayload,
    CompanySlugCheckResult,
    SystemAccessGranted,
    SystemAccessGrantPayload,
    SystemAccessRevoked,
    SystemAccessRevokePayload,
    op_companies_create,
    op_companies_slug_check,
    op_companies_system_access_grant,
    op_companies_system_access_revoke,
)
from core.context import require_context
from core.identity.agreements import (
    Offer,
)
from core.models import StrictBaseModel
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.types import JsonObject
from core.utils.auth_session_rebind import attach_session_auth_cookie
from core.utils.tokens import get_token_service

router = APIRouter(prefix="/api/companies", tags=["public", "companies"])


@router.post("/offer")
async def present_company_offer(body: OfferRequest, response: Response, di: Di) -> Offer:
    response.headers["Cache-Control"] = "private, no-store"
    return await op_agreement_offer(body, user=require_context().user, di=di)


@router.get("/contracts/{ticket_id}")
async def contract_copy(ticket_id: str, di: Di, response: Response) -> JsonObject:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="agreement.json"'
    return await op_contract_copy(ticket_id, user=require_context().user, di=di)


@router.get("/documents")
async def my_documents(
    response: Response, di: Di, limit: Annotated[int, Query(ge=1, le=50)] = 25, offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JsonObject]:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="linnex-agreements.json"'
    return await op_agreement_archive(DocumentPage(limit=limit, offset=offset), user=require_context().user, di=di)


@router.get("/documents/pdf", response_class=Response)
async def my_document_pdf(
    receipt: Annotated[str, Query(pattern=r"^(?:accepted|order):[0-9a-f]{32}$")], di: Di,
) -> Response:
    content = await op_agreement_pdf(receipt, user=require_context().user, di=di)
    return Response(content, media_type="application/pdf", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'attachment; filename="Linnex-{receipt.replace(":", "-")}.pdf"',
    })


class SystemAccessRequest(StrictBaseModel):
    role: str


@router.post("/check-slug", response_model=CompanySlugCheckResult)
async def check_slug(body: CompanySlugCheckPayload, di: Di) -> CompanySlugCheckResult:
    return await op_companies_slug_check(body, user=require_context().user, di=di)


@router.post("", response_model=CompanyCreated)
async def create_company(
    request_body: CompanyCreatePayload, request: Request, response: Response, di: Di
) -> CompanyCreated:
    """Создание компании; SESSION JWT перевыпускается на неё в cookie (граница HTTP)."""
    user = require_context().user
    created = await op_companies_create(
        request_body,
        user=user,
        di=di,
    )
    session_token = get_token_service().create_token(user.user_id, created.company_id, email=user.email)
    attach_session_auth_cookie(response, request, session_token)
    return created


@router.post("/{company_id}/system-access", response_model=SystemAccessGranted)
async def enter_company_as_system_member(
    company_id: str, payload: SystemAccessRequest, di: Di
) -> SystemAccessGranted:
    return await op_companies_system_access_grant(
        SystemAccessGrantPayload(company_id=company_id, role=payload.role),
        user=require_context().user,
        di=di,
    )


@router.delete("/{company_id}/system-access", response_model=SystemAccessRevoked)
async def leave_company_as_system_member(
    company_id: str, request: Request, response: Response, di: Di
) -> SystemAccessRevoked:
    user = require_context().user
    revoked = await op_companies_system_access_revoke(
        SystemAccessRevokePayload(company_id=company_id), user=user, di=di
    )
    if revoked.switched_to_system:
        system_roles = user.companies.get(SYSTEM_COMPANY_ID)
        if not system_roles:
            raise ValueError("User has no roles in the system company")
        refreshed_token = get_token_service().create_token(
            user_id=user.user_id, company_id=SYSTEM_COMPANY_ID, roles=system_roles, email=user.email
        )
        attach_session_auth_cookie(response, request, refreshed_token)
    return revoked
