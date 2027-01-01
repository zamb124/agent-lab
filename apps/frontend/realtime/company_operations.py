"""Команды консоли компании: настройки, команда, инвайты, API-ключи, статус сервисов."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from oxyde import atomic
from pydantic import Field

from apps.frontend.di import Di
from apps.frontend.models import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyListItem,
    ApiKeyRotated,
    ApiKeyUpdate,
    CompanySettingsResponse,
    CompanySettingsUpdate,
    CompanySettingsUpdatedCompany,
    CompanySettingsUpdateResponse,
    RouterKeyPause,
    RouterKeyRotation,
    TeamMemberRemoveResponse,
    TeamMemberRoleUpdateResponse,
    TeamMemberUpdate,
)
from apps.search.tasks.task_names import TASK_REFRESH_COMPANY_SEARCH_BALANCES
from core.ai.provider_balances import manual_balance_statuses
from core.ai.router_access import RouterProjectCatalog
from core.ai.router_identity import InvalidRouterKey
from core.ai.task_names import TASK_REFRESH_COMPANY_AI_BALANCES
from core.billing.router import (
    RouterDailyBudget,
    RouterProjectActivity,
    RouterProjectBudget,
    RouterProjectLimits,
)
from core.context import require_active_company
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.identity.company_membership import (
    remove_company_membership,
    set_company_member_roles,
)
from core.identity.legal_access import current_workspace
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.api_key import ApiKeyRecord, KeyStateConflict
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.models.router_key import ROUTER_SCOPE, RouterKeyId, RouterKeyPolicy, RouterProjectId
from core.models.router_key_change import RouterKeyAction, RouterKeyChange
from core.models.router_project_limit import RouterProjectLimit
from core.pagination import OffsetPage, decode_cursor
from core.provider_balances import ProviderBalances
from core.request_scope import require_company, require_company_admin, require_system_viewer
from core.utils.invite_tokens import INVITE_EXPIRES_SECONDS, get_invite_token_service
from core.utils.time import Instant, format_instant, utcnow
from core.websocket import EmptyPayload, raise_invalid

logger = get_logger(__name__)

COMPANY_ROLES: frozenset[str] = frozenset({"owner", "admin", "developer", "viewer"})
API_KEY_SCOPES: frozenset[str] = frozenset(
    {"agents:read", "agents:write", "networkle:read", "networkle:write", "rag:read", "rag:write", "billing:read", ROUTER_SCOPE}
)


class RouterActivityPayload(StrictBaseModel):
    project_id: RouterProjectId
    key_id: RouterKeyId | None = None
    operation_id: UUID | None = None
    cursor: str | None = None


class OffsetPayload(StrictBaseModel):
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class TeamMemberRolesUpdatePayload(TeamMemberUpdate):
    user_id: str = Field(min_length=1)


class TeamMemberIdPayload(StrictBaseModel):
    user_id: str = Field(min_length=1)


class InviteGeneratePayload(StrictBaseModel):
    role: str = "developer"


class InviteGenerated(StrictBaseModel):
    invite_url: str
    role: str
    expires_in_seconds: int


class ApiKeyIdPayload(StrictBaseModel):
    key_id: str = Field(min_length=1)


class ApiKeyRenamePayload(ApiKeyUpdate):
    key_id: str = Field(min_length=1)


class RouterKeyPausePayload(RouterKeyPause):
    key_id: RouterKeyId


class RouterKeyRotationPayload(RouterKeyRotation):
    key_id: RouterKeyId


class RouterKeyHistoryPayload(StrictBaseModel):
    key_id: RouterKeyId
    before: int | None = Field(default=None, ge=1)


class RouterKeyEvent(StrictBaseModel):
    revision: int
    actor_id: str
    action: RouterKeyAction
    created_at: Instant
    overlap_until: Instant | None


class ArchivedRouterKey(StrictBaseModel):
    key_id: RouterKeyId
    name: str
    project_id: RouterProjectId
    created_at: Instant


class RouterKeyHistory(StrictBaseModel):
    key_id: RouterKeyId
    items: list[RouterKeyEvent]
    next_before: int | None


class ApiKeyRenamed(ApiKeyListItem):
    success: bool = True


class ApiKeyRevoked(StrictBaseModel):
    success: bool = True
    message: str = "API ключ отозван"


def _company_settings(company: Company, *, can_view_provider_balances: bool) -> CompanySettingsResponse:
    return CompanySettingsResponse(
        can_view_provider_balances=can_view_provider_balances,
        company_id=company.company_id,
        name=company.name,
        subdomain=company.subdomain,
        owner_user_id=company.owner_user_id,
        status=company.status,
        monthly_budget=company.monthly_budget,
        tariff_plan=company.tariff_plan.value,
        created_at=format_instant(company.created_at),
        metadata=company.metadata,
    )


async def op_provider_balances_list(
    payload: EmptyPayload, *, user: User, di: Di
) -> ProviderBalances:
    _ = payload, user
    if require_company().company_id == SYSTEM_COMPANY_ID:
        _ = await require_system_viewer(di.authz_service)
        return await di.provider_balance_store.snapshot(manual_ai=manual_balance_statuses(di.llm))
    scope = await require_company_admin(di.authz_service)
    company = await Company.get(scope.company_id)
    if company is None or company.status != "active":
        raise PlatformNotFoundError("Company not found", error_code="not_found")
    return await di.provider_balance_store.company_snapshot(
        company, scope.user_id, {"ai": TASK_REFRESH_COMPANY_AI_BALANCES, "search": TASK_REFRESH_COMPANY_SEARCH_BALANCES},
    )


async def op_company_settings_get(
    payload: EmptyPayload, *, user: User, di: Di
) -> CompanySettingsResponse:
    _ = payload, user
    scope = require_company()
    allowed = scope.company_id == SYSTEM_COMPANY_ID or await di.authz_service.check_company_admin(
        company_id=scope.company_id, user_id=scope.user_id,
    )
    return _company_settings(require_active_company(), can_view_provider_balances=allowed)


async def op_company_settings_update(
    payload: CompanySettingsUpdate, *, user: User, di: Di
) -> CompanySettingsUpdateResponse:
    _ = user
    _ = await require_company_admin(di.authz_service)
    company = require_active_company()
    if payload.monthly_budget is not None and payload.monthly_budget < 0:
        raise_invalid(ValueError("monthly_budget cannot be negative"))
    if payload.name is not None or payload.monthly_budget is not None or payload.metadata is not None:
        async with atomic(using="shared"):
            company = await Company.lock_by_id(company.company_id)
            fields: list[str] = []
            if payload.name is not None:
                company.name = payload.name
                fields.append("name")
            if payload.monthly_budget is not None:
                company.monthly_budget = payload.monthly_budget
                fields.append("monthly_budget")
            if payload.metadata is not None:
                company.metadata.update(payload.metadata)
                fields.append("metadata")
            _ = await company.save(update_fields=fields)
        logger.info("company.settings.updated", company_id=company.company_id)
    return CompanySettingsUpdateResponse(
        message="Настройки обновлены",
        company=CompanySettingsUpdatedCompany(
            name=company.name,
            monthly_budget=company.monthly_budget,
            metadata=company.metadata,
        ),
    )


async def _require_member(di: Di, user_id: str) -> tuple[Company, User]:
    scope = await require_company_admin(di.authz_service)
    # Состав команды мог измениться в другом процессе после заполнения кэша middleware.
    company = await Company.get(scope.company_id)
    if company is None or user_id not in company.members:
        raise PlatformNotFoundError("Member not found", error_code='not_found')
    target_user = await User.get(user_id)
    if target_user is None:
        raise PlatformNotFoundError("User not found", error_code='not_found')
    return company, target_user


async def op_team_member_roles_update(
    payload: TeamMemberRolesUpdatePayload, *, user: User, di: Di
) -> TeamMemberRoleUpdateResponse:
    _ = user
    company, target_user = await _require_member(di, payload.user_id)
    if payload.user_id == company.owner_user_id and "owner" not in payload.roles:
        raise_invalid(ValueError("cannot remove owner role from the company owner"))
    for role in payload.roles:
        if role not in COMPANY_ROLES:
            raise_invalid(ValueError(f"invalid role: {role}"))
    roles = await set_company_member_roles(
        authz=di.authz_service,
        company=company,
        user=target_user,
        roles=payload.roles,
    )
    logger.info("team.member.roles_updated", user_id=payload.user_id, company_id=company.company_id)
    return TeamMemberRoleUpdateResponse(user_id=payload.user_id, roles=roles)


async def op_team_member_remove(
    payload: TeamMemberIdPayload, *, user: User, di: Di
) -> TeamMemberRemoveResponse:
    _ = user
    company, target_user = await _require_member(di, payload.user_id)
    if payload.user_id == company.owner_user_id:
        raise_invalid(ValueError("cannot remove the company owner"))
    await remove_company_membership(
        authz=di.authz_service,
        company=company,
        user=target_user,
        allow_empty_companies=True,
    )
    logger.info("team.member.removed", user_id=payload.user_id, company_id=company.company_id)
    return TeamMemberRemoveResponse(message="Участник удален из команды")


async def op_invites_generate(
    payload: InviteGeneratePayload, *, user: User, di: Di
) -> InviteGenerated:
    """Одноразовая ссылка-приглашение в компанию; принимает её HTTP `/api/invites/accept` (ставит cookie)."""
    scope = await require_company_admin(di.authz_service)
    if payload.role not in COMPANY_ROLES:
        raise_invalid(ValueError(f"invalid role. allowed: {', '.join(sorted(COMPANY_ROLES))}"))
    token, _ = get_invite_token_service().create(
        company_id=scope.company_id, role=payload.role, invited_by=user.user_id
    )
    expires_at = utcnow() + timedelta(seconds=INVITE_EXPIRES_SECONDS)
    invite_url = await di.short_link_service.mint_company_invite(token, expires_at)
    logger.info("invites.generated", company_id=scope.company_id, role=payload.role)
    return InviteGenerated(invite_url=invite_url, role=payload.role, expires_in_seconds=INVITE_EXPIRES_SECONDS)


async def _attach_router_budgets(company_id: str, items: list[ApiKeyListItem], di: Di) -> None:
    limits = {
        item.key_id: item.router_policy.daily_limit_rub
        for item in items if item.router_policy is not None and item.router_policy.billing_mode == "managed"
    }
    if limits:
        budgets = await di.billing_service.router_key_budgets(company_id, limits, at=utcnow())
        for item in items:
            item.router_budget = budgets.get(item.key_id)


async def op_router_project_models_list(
    payload: OffsetPayload, *, user: User, di: Di,
) -> OffsetPage[RouterProjectCatalog]:
    _ = user
    scope = await require_company_admin(di.authz_service)
    access = di.router_http.access
    items: list[RouterProjectCatalog] = []
    total = 0
    if access is not None:
        company = await Company.get(scope.company_id)
        if company is None:
            raise PlatformNotFoundError("Company not found", error_code="not_found")
        items, total = await access.project_catalogs(company, scope.user_id, offset=payload.offset, limit=payload.limit)
    return OffsetPage[RouterProjectCatalog](items=items, total=total, limit=payload.limit, offset=payload.offset)


async def op_router_project_activity(
    payload: RouterActivityPayload, *, user: User, di: Di,
) -> RouterProjectActivity:
    _ = user
    scope = await require_company_admin(di.authz_service)
    before = None
    if payload.cursor is not None:
        if payload.operation_id is not None or not 1 <= len(payload.cursor) <= 512:
            raise_invalid(ValueError("Use either a page cursor or a request ID"))
        try:
            stamp, anchor = decode_cursor(payload.cursor)
            before = stamp, str(UUID(anchor))
        except ValueError:
            raise_invalid(ValueError("Invalid activity cursor"))
    return await di.billing_service.router_project_activity(
        scope.company_id, payload.project_id, key_id=payload.key_id, operation_id=payload.operation_id, before=before,
    )


async def op_router_project_limits_list(
    payload: OffsetPayload, *, user: User, di: Di,
) -> OffsetPage[RouterProjectBudget]:
    _ = user
    scope = await require_company_admin(di.authz_service)
    at = utcnow()
    projects, total = await RouterProjectLimit.page_by_project_id_asc(
        scope.company_id, payload.limit, payload.offset, *RouterDailyBudget.window(at),
    )
    budgets = await di.billing_service.router_project_budgets(scope.company_id, projects, at=at)
    return OffsetPage[RouterProjectBudget](
        items=[budgets[project] for project in projects], total=total, limit=payload.limit, offset=payload.offset,
    )


async def op_router_project_limits_update(
    payload: RouterProjectLimits, *, user: User, di: Di,
) -> RouterProjectBudget:
    scope = await require_company_admin(di.authz_service)
    return await di.billing_service.update_router_project_limits(scope.company_id, user.user_id, payload)


async def op_api_keys_list(
    payload: OffsetPayload, *, user: User, di: Di
) -> OffsetPage[ApiKeyListItem]:
    _ = user
    scope = require_company()
    admin = await di.authz_service.check_company_admin(company_id=scope.company_id, user_id=scope.user_id)
    records, total = await ApiKeyRecord.page_by_created_at_desc(
        scope.company_id, limit=payload.limit, offset=payload.offset, view="active" if admin else "platform",
    )
    items = [ApiKeyListItem.model_validate(row, from_attributes=True) for row in records]
    await _attach_router_budgets(scope.company_id, items, di)
    return OffsetPage[ApiKeyListItem](
        items=items, total=total, limit=payload.limit, offset=payload.offset
    )


async def op_api_keys_create(
    payload: ApiKeyCreate, *, user: User, di: Di
) -> ApiKeyCreated:
    """Секрет показывается один раз: в БД хранится только sha256 и префикс."""
    scope = await require_company_admin(di.authz_service)
    for key_scope in payload.scopes:
        if key_scope not in API_KEY_SCOPES:
            raise_invalid(
                ValueError(f"invalid scope: {key_scope}. allowed: {', '.join(sorted(API_KEY_SCOPES))}")
            )
    try:
        async with atomic(using="shared"):
            company = await current_workspace(scope.company_id, user.user_id, lock=True)
            access = None
            if payload.router_policy is not None:
                if not payload.router_offers or payload.router_issuance_id is None:
                    raise_invalid(ValueError("Confirm the current Router offers and issuance ID"))
                access = di.router_http.access
                # Same company lock as the insert. A lost response can be reconciled
                # even after the catalog changes, without issuing another credential.
                key_id = ApiKeyRecord.router_key_id(scope.company_id, user.user_id, payload.router_issuance_id)
                existing = await ApiKeyRecord.get(key_id)
                if existing is not None:
                    if (
                        existing.revoked or existing.company_id != scope.company_id or existing.created_by != user.user_id
                        or existing.name != payload.name or existing.scopes != payload.scopes
                        or existing.router_policy is None
                        or RouterKeyPolicy.model_validate(existing.router_policy) != payload.router_policy
                    ):
                        raise PlatformConflictError("Issuance ID already used", error_code="router_issuance_conflict")
                    result = ApiKeyCreated.from_record(existing, None)
                    await _attach_router_budgets(scope.company_id, [result], di)
                    return result
                if access is None or not await access.matches_offers(
                    company, scope.user_id, payload.router_policy, payload.router_offers,
                ):
                    raise PlatformConflictError("Review the current project catalog", error_code="router_catalog_changed")
            elif payload.router_offers is not None or payload.router_issuance_id is not None:
                raise_invalid(ValueError("Unexpected Router offers"))
            record, secret = await ApiKeyRecord.issue(
                company_id=scope.company_id, name=payload.name, scopes=payload.scopes, created_by=user.user_id,
                router_policy=payload.router_policy, router_issuance_id=payload.router_issuance_id,
            )
            if access is not None and access.catalog_revision:
                await access.publish_catalog(record.key_id)
    except InvalidRouterKey as exc:
        raise PlatformConflictError("Review the current project catalog", error_code="router_catalog_changed") from exc
    except ValueError as exc:
        raise_invalid(exc)
    logger.info("api_keys.created", key_id=record.key_id, company_id=scope.company_id)
    return ApiKeyCreated.from_record(record, secret)


async def op_api_keys_rename(
    payload: ApiKeyRenamePayload, *, user: User, di: Di
) -> ApiKeyRenamed:
    scope = await require_company_admin(di.authz_service)
    updated = await ApiKeyRecord.update_name_by_key_id(payload.key_id, scope.company_id, payload.name, user.user_id)
    if not updated:
        raise PlatformNotFoundError("Key not found", error_code='not_found')
    result = ApiKeyRenamed.model_validate(updated, from_attributes=True)
    await _attach_router_budgets(scope.company_id, [result], di)
    return result


async def op_router_key_pause(
    payload: RouterKeyPausePayload, *, user: User, di: Di,
) -> ApiKeyListItem:
    scope = await require_company_admin(di.authz_service)
    try:
        key = await ApiKeyRecord.change_access(
            payload.key_id, scope.company_id, user.user_id, "paused" if payload.paused else "resumed",
            revision=payload.revision,
        )
    except KeyStateConflict as exc:
        raise PlatformConflictError("Review key status and expiration", error_code="router_key_changed") from exc
    if key is None:
        raise PlatformNotFoundError("Router key not found", error_code="not_found")
    result = ApiKeyListItem.model_validate(key, from_attributes=True)
    await _attach_router_budgets(scope.company_id, [result], di)
    return result


async def op_router_key_rotate(
    payload: RouterKeyRotationPayload, *, user: User, di: Di,
) -> ApiKeyRotated:
    scope = await require_company_admin(di.authz_service)
    try:
        async with atomic(using="shared"):
            rotated = await ApiKeyRecord.rotate(
                payload.key_id, scope.company_id, user.user_id, revision=payload.revision, mode=payload.mode,
            )
            if rotated is None:
                raise PlatformNotFoundError("Router key not found", error_code="not_found")
            key, secret = rotated
            result = ApiKeyRotated.model_validate({
                **key.model_dump(include=set(ApiKeyListItem.model_fields)), "secret": secret,
            })
            await _attach_router_budgets(scope.company_id, [result], di)
            return result
    except KeyStateConflict as exc:
        raise PlatformConflictError("Review key status and expiration", error_code="router_key_changed") from exc


async def op_router_key_archive(
    payload: OffsetPayload, *, user: User, di: Di,
) -> OffsetPage[ArchivedRouterKey]:
    _ = user
    scope = await require_company_admin(di.authz_service)
    rows, total = await ApiKeyRecord.page_by_created_at_desc(
        scope.company_id, limit=payload.limit, offset=payload.offset, view="router_archive",
    )
    return OffsetPage[ArchivedRouterKey](
        items=[ArchivedRouterKey(
            key_id=row.key_id, name=row.name, created_at=row.created_at,
            project_id=RouterKeyPolicy.model_validate(row.router_policy).project_id,
        ) for row in rows],
        total=total, limit=payload.limit, offset=payload.offset,
    )


async def op_router_key_history(
    payload: RouterKeyHistoryPayload, *, user: User, di: Di,
) -> RouterKeyHistory:
    _ = user
    scope = await require_company_admin(di.authz_service)
    page_size = 20
    rows = await RouterKeyChange.page_by_revision_desc(scope.company_id, payload.key_id, payload.before, limit=page_size + 1)
    page = rows[:page_size]
    return RouterKeyHistory(
        key_id=payload.key_id,
        items=[RouterKeyEvent.model_validate(row, from_attributes=True) for row in page],
        next_before=page[-1].revision if len(rows) > page_size else None,
    )


async def op_api_keys_revoke(
    payload: ApiKeyIdPayload, *, user: User, di: Di
) -> ApiKeyRevoked:
    scope = await require_company_admin(di.authz_service)
    revoked = await ApiKeyRecord.change_access(payload.key_id, scope.company_id, user.user_id, "revoked")
    if revoked is None:
        raise PlatformNotFoundError("Key not found or already revoked", error_code='not_found')
    return ApiKeyRevoked()
