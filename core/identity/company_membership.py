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
    active_company_id: str

    @classmethod
    def current(cls, company: Company, user: User) -> _Membership:
        return cls(company.members.get(user.user_id), user.companies.get(company.company_id), user.active_company_id)

    async def store(self, company: Company, user: User) -> None:
        """Commit both sides together. Publish the new in-memory state only after commit."""
        companies = dict(user.companies)
        if self.user_roles is None:
            _ = companies.pop(company.company_id, None)
        else:
            companies[company.company_id] = list(self.user_roles)
        updated = user.model_copy(update={
            "companies": companies, "active_company_id": self.active_company_id, "updated_at": utcnow(),
        })
        async with atomic(using="shared"):
            if self.company_roles is not None:
                stored = await Company.put_member_roles(company.company_id, user.user_id, self.company_roles)
            elif user.user_id in company.members:
                stored = await Company.discard_member(company.company_id, user.user_id)
            else:
                stored = company
            _ = await User.set(updated)
        company.members = stored.members
        company.updated_at = stored.updated_at
        user.companies = updated.companies
        user.active_company_id = updated.active_company_id
        user.updated_at = updated.updated_at


async def set_company_member_roles(
    *,
    authz: AuthzService,
    company: Company,
    user: User,
    roles: Sequence[str],
) -> list[str]:
    """Пишет обе стороны членства и восстанавливает их при ошибке OpenFGA."""
    normalized = _normalize_roles(roles)
    previous = _Membership.current(company, user)
    await _Membership(normalized, normalized, user.active_company_id).store(company, user)
    try:
        await sync_company_member_roles(
            authz, company_id=company.company_id, user_id=user.user_id, roles=normalized,
        )
    except AuthzUnavailable:
        await previous.store(company, user)
        raise
    await get_membership_revocation_registry().unrevoke(user.user_id, company.company_id)
    return normalized


async def remove_company_membership(
    *,
    authz: AuthzService,
    company: Company,
    user: User,
    allow_empty_companies: bool = False,
) -> None:
    """Снимает членство с обеих сторон и удаляет OpenFGA tuples."""
    previous = _Membership.current(company, user)
    active = user.active_company_id
    if previous.user_roles is not None and active == company.company_id:
        active = next((key for key in user.companies if key != company.company_id), "")
        if not active and not allow_empty_companies:
            raise ValueError(f"user {user.user_id} has no companies after leaving {company.company_id}")
    changed = previous.company_roles is not None or previous.user_roles is not None
    if changed:
        await _Membership(None, None, active).store(company, user)
    try:
        await remove_company_member(authz, company_id=company.company_id, user_id=user.user_id)
    except AuthzUnavailable:
        if changed:
            await previous.store(company, user)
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
    merged_groups = list(dict.fromkeys([*user.groups, *_SYSTEM_ACTOR_GROUPS]))
    if merged_groups != user.groups:
        user.groups = merged_groups
    if company is None:
        user.companies[company_id] = list(_SYSTEM_ACTOR_ROLES)
        user.updated_at = utcnow()
        _ = await User.set(user)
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
