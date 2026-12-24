"""Company membership domain mutations + OpenFGA sync (PDP только FGA)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from oxyde import atomic

from core.authz.company_sync import remove_company_member, sync_company_member_roles
from core.authz.errors import AuthzUnavailable
from core.authz.group_sync import sync_user_groups
from core.authz.service import AuthzService
from core.identity.membership_revocation import get_membership_revocation_registry
from core.models.identity_models import Company, User, UserStatus
from core.utils.time import utcnow


def _normalize_roles(roles: Sequence[str]) -> list[str]:
    normalized: list[str] = []
    for role in roles:
        clean = role.strip()
        if clean and clean not in normalized:
            normalized.append(clean)
    if not normalized:
        raise ValueError("company membership roles must be non-empty")
    return normalized


@dataclass(frozen=True, slots=True)
class _Membership:
    company_roles: list[str] | None
    user_roles: list[str] | None
    active_company_id: str | None = None
    status: UserStatus | None = None

    async def store(
        self, company: Company, user: User, *, allow_empty: bool = True,
    ) -> _Membership:
        """Merge just this membership. Never hold a row lock over an OpenFGA call."""
        cid = company.company_id
        async with atomic(using="shared"):
            updated = await User.for_membership_update(user, create=self.user_roles is not None)
            previous = _Membership(
                company.members.get(user.user_id), updated.companies.get(cid), updated.active_company_id,
                status=updated.status if self.status is not None else None,
            )
            if self.user_roles is None:
                _ = updated.companies.pop(cid, None)
                if updated.active_company_id == cid and previous.user_roles is not None:
                    updated.active_company_id = next(iter(updated.companies), "")
                    if not updated.active_company_id and not allow_empty:
                        raise ValueError(f"user {user.user_id} has no companies after leaving {cid}")
            else:
                updated.companies[cid] = list(self.user_roles)
            if self.active_company_id is not None:
                updated.active_company_id = self.active_company_id
            if self.company_roles is not None:
                stored = await Company.put_member_roles(cid, user.user_id, self.company_roles)
            elif previous.company_roles is not None:
                stored = await Company.discard_member(cid, user.user_id)
            else:
                stored = company
            await _save_roster(updated, status=self.status)
        company.members = stored.members
        company.updated_at = stored.updated_at
        user.companies = updated.companies
        user.groups = updated.groups
        user.active_company_id = updated.active_company_id
        user.status = updated.status
        user.updated_at = updated.updated_at
        return previous


async def _save_roster(user: User, *, status: UserStatus | None = None) -> None:
    fields = ["companies", "active_company_id", "updated_at"]
    if status is not None and user.status != status:
        user.status = status
        fields.append("status")
    if user.user_id == SYSTEM_ACTOR_USER_ID:
        user.groups = list(dict.fromkeys([*user.groups, *_SYSTEM_ACTOR_GROUPS]))
        fields.append("groups")
    user.updated_at = utcnow()
    _ = await user.save(update_fields=fields)


async def set_company_member_roles(
    *,
    authz: AuthzService,
    company: Company,
    user: User,
    roles: Sequence[str],
) -> list[str]:
    """Пишет обе стороны членства и восстанавливает их при ошибке OpenFGA."""
    normalized = _normalize_roles(roles)
    activate = company.company_id if user.active_company_id == company.company_id else None
    previous = await _Membership(normalized, normalized, activate).store(company, user)
    try:
        await sync_company_member_roles(
            authz, company_id=company.company_id, user_id=user.user_id, roles=normalized,
        )
    except AuthzUnavailable:
        _ = await previous.store(company, user)
        raise
    await get_membership_revocation_registry().unrevoke(user.user_id, company.company_id)
    return normalized


async def remove_company_membership(
    *,
    authz: AuthzService,
    company: Company,
    user: User,
    allow_empty_companies: bool = False,
    deactivate_user: bool = False,
) -> None:
    """Снимает членство с обеих сторон и удаляет OpenFGA tuples."""
    removal = _Membership(None, None, status=UserStatus.INACTIVE if deactivate_user else None)
    previous = await removal.store(company, user, allow_empty=allow_empty_companies)
    try:
        await remove_company_member(authz, company_id=company.company_id, user_id=user.user_id)
    except AuthzUnavailable:
        _ = await previous.store(company, user)
        raise
    await get_membership_revocation_registry().revoke(user.user_id, company.company_id)


async def sync_existing_company_member(
    *,
    authz: AuthzService,
    company_id: str,
    user_id: str,
    roles: Sequence[str],
) -> None:
    """Только OpenFGA sync после внешней мутации membership (merge/bootstrap)."""
    await sync_company_member_roles(
        authz,
        company_id=company_id,
        user_id=user_id,
        roles=roles,
    )


SYSTEM_ACTOR_USER_ID = "system"
_SYSTEM_ACTOR_ROLES: tuple[str, ...] = ("owner", "admin")
_SYSTEM_ACTOR_GROUPS: tuple[str, ...] = ("admin", "developers")


async def ensure_system_actor_membership(*, authz: AuthzService, company_id: str) -> None:
    """Двустороннее членство ``user:system`` — roster и OpenFGA грант вместе.

    Middleware создаёт ``User('system')`` как internal runtime user с roster
    ``['guest']``: FGA-только грант при таком roster стирается первым же
    roster-derived sync — поэтому roster здесь приводится к owner/admin.
    Компании без строки (init до создания) получают user-side roster + FGA.
    """
    company = await Company.get(company_id)
    user = await User.get(SYSTEM_ACTOR_USER_ID)
    if user is None:
        user = User(
            user_id=SYSTEM_ACTOR_USER_ID,
            name="System",
            status=UserStatus.ACTIVE,
            groups=list(_SYSTEM_ACTOR_GROUPS),
            companies={},
            active_company_id=company_id,
            emails=[],
            attributes={"kind": "internal_platform_context", "runtime_identity": True},
        )
    if company is None:
        async with atomic(using="shared"):
            current = await User.for_membership_update(user, create=True)
            current.companies[company_id] = list(_SYSTEM_ACTOR_ROLES)
            await _save_roster(current)
        await sync_company_member_roles(
            authz,
            company_id=company_id,
            user_id=SYSTEM_ACTOR_USER_ID,
            roles=_SYSTEM_ACTOR_ROLES,
        )
    else:
        _ = await set_company_member_roles(
            authz=authz,
            company=company,
            user=user,
            roles=_SYSTEM_ACTOR_ROLES,
        )
    await sync_user_groups(
        authz,
        user_id=SYSTEM_ACTOR_USER_ID,
        groups=list(_SYSTEM_ACTOR_GROUPS),
        company_ids=[company_id],
        previous_groups=[],
    )
