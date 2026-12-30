"""Self-service agreement presentation and personal evidence export."""

import asyncio
from uuid import uuid4

import jwt
from pydantic import Field

from apps.frontend.di import Di
from apps.frontend.realtime.companies_operations import CompanyDraft
from core.context import require_context
from core.errors.boundary import PlatformAccessDeniedError, PlatformNotFoundError
from core.identity.agreements import (
    Offer,
    export_receipt,
    legal_session,
    personal_archive,
    prepare_offer,
)
from core.identity.receipt_pdf import render_confirmation
from core.models import StrictBaseModel
from core.models.agreement_models import Party
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, LegalRecord, User
from core.models.identity_models.legal_record import document_digest
from core.platform_brand.resolver import resolve_brand_domain
from core.request_scope import require_system_admin
from core.types import JsonObject
from core.utils.invite_tokens import get_invite_token_service
from core.websocket import WsCommandError
from core.worktracker.models import QueueAssignment, WorkItemState, WorkQueue


class DocumentPage(StrictBaseModel):
    limit: int = Field(default=25, ge=1, le=50)
    offset: int = Field(default=0, ge=0)


async def op_agreement_archive(payload: DocumentPage, *, user: User, di: Di) -> list[JsonObject]:
    _ = di
    return await personal_archive(user, limit=payload.limit, offset=payload.offset)


async def op_agreement_pdf(receipt_id: str, *, user: User, di: Di) -> bytes:
    """Same personal scope as the list, even if a link is forwarded to another session."""
    _ = di
    _ = legal_session(user)
    receipt = await LegalRecord.get(receipt_id)
    if (receipt is None or receipt.actor_id != user.user_id or receipt.host != resolve_brand_domain(require_context().host)
            or receipt.purpose not in {"accepted", "joined", "order"}):
        raise PlatformNotFoundError("Document unavailable")
    return await asyncio.to_thread(render_confirmation, receipt, await receipt.original())


async def op_contract_copy(ticket_id: str, *, user: User, di: Di) -> JsonObject:
    _ = legal_session(user)
    _ = await require_system_admin(di.authz_service)
    try:
        item = await di.work_items.require_visible(SYSTEM_COMPANY_ID, ticket_id, user.user_id)
    except ValueError as exc:
        raise PlatformAccessDeniedError("Contract unavailable") from exc
    if (not item.queue_only or not isinstance(item.assignment, QueueAssignment)
            or item.assignment.work_queue_id != WorkQueue.CONTRACTS_ID or item.state != WorkItemState.DONE
            or not ticket_id.startswith("wi_contract_")):
        raise PlatformAccessDeniedError("Contract unavailable")
    receipt = await LegalRecord.get("accepted:" + ticket_id.removeprefix("wi_contract_"))
    if receipt is None or receipt.purpose != "accepted":
        raise PlatformAccessDeniedError("Receipt unavailable")
    return await export_receipt(receipt)


class OfferRequest(StrictBaseModel):
    draft: CompanyDraft
    party: Party


async def op_agreement_offer(payload: OfferRequest, *, user: User, di: Di) -> Offer:
    """Interactive registration only. No delegation to API keys or agents."""
    _ = di
    ctx = require_context()
    return await prepare_offer(
        user, scope=payload.draft.scope(), party=payload.party,
        subject_id=str(uuid4()), language=ctx.language,
    )


class PreviewInviteRequest(StrictBaseModel):
    short_code: str

class PreviewInviteResponse(StrictBaseModel):
    company_id: str
    company_name: str
    role: str
    invited_by_user_id: str
    invited_by_name: str


async def read_invite_preview(body: PreviewInviteRequest, di: Di) -> PreviewInviteResponse:
    """
    Возвращает данные приглашения для экрана /join без авторизации.
    Не расходует одноразовый токен.
    """
    code = body.short_code.strip()
    if code == "":
        raise WsCommandError("ws_invalid_payload", "Invite code is not set", error_code="ws_invalid_payload")

    short = di.short_link_service
    jwt_str = await short.get_invite_jwt_by_code(code)
    if jwt_str is None:
        raise WsCommandError("not_found", "Invite link not found or expired", error_code="not_found")

    svc = get_invite_token_service()
    try:
        invite = svc.validate(jwt_str)
    except jwt.ExpiredSignatureError:
        raise WsCommandError("gone", "Invite link is stale", error_code="gone")
    except (jwt.InvalidTokenError, ValueError):
        raise WsCommandError("forbidden", "Invalid invite link", error_code="forbidden")

    if await svc.jti_already_used(invite.jti):
        raise WsCommandError("gone", "Invite link has already been used", error_code="gone")

    company = await Company.get(invite.company_id)
    if not company:
        raise WsCommandError("not_found", "Company not found or was deleted", error_code="not_found")

    inviter = await User.get(invite.invited_by)
    if not inviter:
        raise WsCommandError("not_found", "Invite initiator not found", error_code="not_found")

    return PreviewInviteResponse(
        company_id=company.company_id,
        company_name=company.name,
        role=invite.role,
        invited_by_user_id=inviter.user_id,
        invited_by_name=inviter.name,
    )

def invite_scope(company_id: str, name: str, role: str, code: str) -> JsonObject:
    return {"company": company_id, "name": name, "role": role, "invitation": document_digest(code.strip())}


async def op_agreement_invite(payload: PreviewInviteRequest, *, user: User, di: Di) -> Offer:
    preview = await read_invite_preview(payload, di)
    return await prepare_offer(
        user, subject_id=preview.company_id, party=None, language=require_context().language,
        scope=invite_scope(preview.company_id, preview.company_name, preview.role, payload.short_code),
    )
