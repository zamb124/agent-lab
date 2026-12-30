"""Команды компаний: проверка slug, создание, system-access участников компании system.

Перевыпуск SESSION JWT и `Set-Cookie` — граница HTTP (REST-зеркало через
`attach_session_auth_cookie`); по WS клиент после создания компании делает полную
навигацию на `redirect_url`, и `AuthMiddleware` (host-wins) перепривязывает сессию сам.
"""

from __future__ import annotations

from oxyde import atomic
from pydantic import Field, field_validator

from apps.frontend.di import Di
from apps.idle.tasks.task_names import TASK_INIT_NEW_COMPANY
from core.context import require_context
from core.db.advisory_lock import session_advisory_lock
from core.errors.boundary import (
    PlatformAccessDeniedError,
    PlatformConflictError,
    PlatformNotFoundError,
)
from core.identity.agreements import accept_offer, validate_offer
from core.identity.company_membership import (
    remove_company_membership,
    set_company_member_roles,
)
from core.identity.legal_access import agreement_for
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.agreement_models import Confirmation
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, LegalRecord, User
from core.namespace import ensure_personal_namespace_for_user
from core.tasks import enqueue
from core.types import JsonObject
from core.utils.domain import build_url
from core.utils.subdomain import validate_slug
from core.utils.time import utcnow
from core.websocket import raise_invalid

logger = get_logger(__name__)

SYSTEM_ASSIGNABLE_ROLES: tuple[str, ...] = ("admin", "developer", "viewer")


class CompanySlugCheckPayload(StrictBaseModel):
    slug: str = Field(min_length=1)


class CompanySlugCheckResult(StrictBaseModel):
    available: bool
    slug: str


class CompanyDraft(StrictBaseModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str = Field(min_length=3, max_length=63)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        if not value.strip() or not value.isprintable():
            raise ValueError("Invalid workspace name")
        return value.strip()

    @field_validator("slug")
    @classmethod
    def valid_slug(cls, value: str) -> str:
        slug = value.lower().strip()
        valid, error = validate_slug(slug)
        if not valid:
            raise ValueError(error)
        return slug

    def scope(self) -> JsonObject:
        return {"workspace": self.name, "slug": self.slug}


class CompanyCreatePayload(StrictBaseModel):
    draft: CompanyDraft
    confirmation: Confirmation


class CompanyCreated(StrictBaseModel):
    company_id: str
    name: str
    subdomain: str
    redirect_url: str


class SystemAccessGrantPayload(StrictBaseModel):
    company_id: str = Field(min_length=1)
    role: str = Field(min_length=1)


class SystemAccessGranted(StrictBaseModel):
    success: bool = True
    company_id: str
    roles: list[str]


class SystemAccessRevokePayload(StrictBaseModel):
    company_id: str = Field(min_length=1)


class SystemAccessRevoked(StrictBaseModel):
    success: bool = True
    company_id: str
    switched_to_system: bool


def _require_system_member(user: User) -> None:
    if SYSTEM_COMPANY_ID not in user.companies:
        raise PlatformAccessDeniedError("Available only to members of the system company", error_code='forbidden')


async def op_companies_slug_check(
    payload: CompanySlugCheckPayload, *, user: User, di: Di
) -> CompanySlugCheckResult:
    _ = user
    _ = di
    slug = payload.slug.lower().strip()
    is_valid, _ = validate_slug(slug)
    if not is_valid:
        return CompanySlugCheckResult(available=False, slug=slug)
    existing = await Company.by_subdomain(slug)
    return CompanySlugCheckResult(available=existing is None, slug=slug)


async def op_companies_create(
    payload: CompanyCreatePayload, *, user: User, di: Di
) -> CompanyCreated:
    received = utcnow()
    host = require_context().host
    async with atomic(using="shared"):
        offer = await validate_offer(user, payload.confirmation, scope=payload.draft.scope(), joining=False)
        slug = payload.draft.slug
        company = await Company.by_subdomain(slug)
        if company is not None and (company.company_id != offer.subject_id or company.owner_user_id != user.user_id):
            raise_invalid(ValueError("this address is already taken"))
        receipt = await accept_offer(offer, payload.confirmation, purpose="accepted", received_at=received)
        if company is None:
            if await LegalRecord.get(f"activated:{offer.subject_id}"):
                raise PlatformAccessDeniedError("Workspace no longer available")
            company = await Company.create(Company(
                company_id=offer.subject_id, name=payload.draft.name, subdomain=slug,
                owner_user_id=user.user_id, status="provisioning",
                metadata={"initialization_status": "pending", "agreement_id": receipt.record_id},
            ))
        elif company.metadata.get("agreement_id") != receipt.record_id:
            raise PlatformAccessDeniedError("Workspace contract mismatch")

    if company.status == "provisioning":
        # Separate connection: never keep a row lock across OpenFGA or namespace calls.
        async with session_advisory_lock(
            di.database.shared_url, "frontend:company_activation", company.company_id, wait_timeout=60,
        ):
            current = await Company.get(company.company_id)
            if (not current or current.owner_user_id != user.user_id or current.subdomain != slug
                    or current.metadata.get("agreement_id") != receipt.record_id):
                raise PlatformConflictError("Company state changed")
            if current.status == "provisioning":
                await _activate(current, user, di, offer, slug)
            else:
                await _check_replay(current, user)
    else:
        await _check_replay(company, user)
    return CompanyCreated(
        company_id=company.company_id, name=company.name, subdomain=slug,
        redirect_url=build_url(host, "/dashboard", slug),
    )


async def _check_replay(company: Company, user: User) -> None:
    # The second request may have authenticated before the first committed membership.
    owner = await User.get(user.user_id)
    if (company.status != "active" or not owner or company.company_id not in owner.companies
            or user.user_id not in company.members):
        raise PlatformAccessDeniedError("Workspace unavailable")
    _ = await agreement_for(company)


async def _activate(company: Company, user: User, di: Di, offer: LegalRecord, slug: str) -> None:
    """A failed projection leaves the accepted document intact and access closed."""
    user.active_company_id = company.company_id
    _ = await set_company_member_roles(authz=di.authz_service, company=company, user=user, roles=["owner"])
    await ensure_personal_namespace_for_user(di.namespace_service, user, company=company)
    async with atomic(using="shared"):
        _ = await LegalRecord.lock(offer.record_id)
        if await LegalRecord.get(f"activated:{company.company_id}"):
            return
        activated = await Company.finish_provisioning(company.company_id)
        if not activated:
            raise PlatformConflictError("Company state changed")
        task = await enqueue(
            TASK_INIT_NEW_COMPANY, company_id=company.company_id, company_name=company.name,
            subdomain=slug, owner_user_id=user.user_id, language=require_context().language.value,
        )
        _ = await LegalRecord.append(
            record_id=f"activated:{company.company_id}", actor_id=user.user_id, purpose="activated",
            subject_id=company.company_id, host=offer.host, data={"offer_id": offer.record_id, "task": task.task_id},
        )
    logger.info("frontend.company_created", company_id=company.company_id, owner_user_id=user.user_id)


async def _require_target_company(company_id: str) -> Company:
    target_company_id = company_id.strip()
    if not target_company_id:
        raise_invalid(ValueError("company_id must not be empty"))
    if target_company_id == SYSTEM_COMPANY_ID:
        raise_invalid(ValueError("cannot change access to the system company through this endpoint"))
    target_company = await Company.get(target_company_id)
    if target_company is None:
        raise PlatformNotFoundError("Company not found", error_code='not_found')
    return target_company


async def op_companies_system_access_grant(
    payload: SystemAccessGrantPayload, *, user: User, di: Di
) -> SystemAccessGranted:
    """Участник компании system входит в чужую компанию с ролью admin/developer/viewer."""
    _require_system_member(user)
    role = payload.role.strip()
    if role not in SYSTEM_ASSIGNABLE_ROLES:
        raise_invalid(ValueError(f"invalid role: {role}. allowed: {', '.join(SYSTEM_ASSIGNABLE_ROLES)}"))
    target_company = await _require_target_company(payload.company_id)
    existing_roles = target_company.members.get(user.user_id, [])
    merged_roles = list(dict.fromkeys([*existing_roles, role]))
    _ = await set_company_member_roles(
        authz=di.authz_service,
        company=target_company,
        user=user,
        roles=merged_roles,
    )
    await ensure_personal_namespace_for_user(di.namespace_service, user, company=target_company)
    return SystemAccessGranted(company_id=target_company.company_id, roles=merged_roles)


async def op_companies_system_access_revoke(
    payload: SystemAccessRevokePayload, *, user: User, di: Di
) -> SystemAccessRevoked:
    """Выход из чужой компании; если она была активной — активная снова `system`."""
    _require_system_member(user)
    target_company = await _require_target_company(payload.company_id)
    if user.user_id not in target_company.members or target_company.company_id not in user.companies:
        raise PlatformNotFoundError("User is not a member of the selected company", error_code='not_found')
    switched_to_system = user.active_company_id == target_company.company_id
    await remove_company_membership(
        authz=di.authz_service,
        company=target_company,
        user=user,
    )
    if switched_to_system:
        user.active_company_id = SYSTEM_COMPANY_ID
        _ = await User.set(user)
    return SystemAccessRevoked(company_id=target_company.company_id, switched_to_system=switched_to_system)
