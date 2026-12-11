"""Live-membership revocation: отзыв членства действует мгновенно во всех процессах.

Recon-находка Ф3: middleware resolver кэширует membership в process-local TTL
(и конструируется per-request — кэш сегодня неживой, но топология может стать
singleton). Реестр отзыва в Redis делает корректность независимой от топологии
кэша: positive membership всегда проверяется против реестра live.
"""
from __future__ import annotations

import pytest

from core.authz import AuthzService
from core.identity.company_membership import (
    remove_company_membership,
    set_company_member_roles,
)
from core.identity.membership_revocation import get_membership_revocation_registry
from core.middleware.auth.company_resolver import CompanyResolver
from core.models.identity_models import Company, User


async def _seed_membership(
    authz_service: AuthzService, unique_id: str
) -> tuple[Company, User, str]:
    company_id = f"co-rev-{unique_id}"
    user_id = f"u-rev-{unique_id}"
    company = Company(
        company_id=company_id,
        name="Rev",
        subdomain=f"rev-{unique_id}",
        members={},
    )
    user = User(
        user_id=user_id,
        name="Rev User",
        companies={company_id: ["member"]},
        active_company_id=company_id,
    )
    _ = await Company.set(company)
    _ = await User.set(user)
    await set_company_member_roles(
        authz=authz_service, company=company, user=user, roles=["member"]
    )
    return company, user, company_id


@pytest.mark.asyncio
async def test_revocation_instant_across_cache_topology(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    """Remove membership → resolver отказывает немедленно, даже при прогретом positive кэше."""
    _ = frontend_di
    company, user, company_id = await _seed_membership(authz_service, unique_id)
    resolver = CompanyResolver()
    # прогрев positive-кэша: член виден
    assert await resolver._cached_user_has_company(user.user_id, company_id) is True

    await remove_company_membership(
        authz=authz_service, company=company, user=user, allow_empty_companies=True
    )

    # реестр зафиксировал отзыв
    registry = get_membership_revocation_registry()
    assert await registry.is_revoked(user.user_id, company_id) is True
    # resolver отказывает мгновенно — positive cache hit не спасает
    assert await resolver._cached_user_has_company(user.user_id, company_id) is False


@pytest.mark.asyncio
async def test_remembership_clears_revocation(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    """Повторное добавление членства стирает revocation-факт — доступ восстанавливается."""
    _ = frontend_di
    company, user, company_id = await _seed_membership(authz_service, unique_id)
    resolver = CompanyResolver()
    assert await resolver._cached_user_has_company(user.user_id, company_id) is True
    await remove_company_membership(
        authz=authz_service, company=company, user=user, allow_empty_companies=True
    )
    registry = get_membership_revocation_registry()
    assert await registry.is_revoked(user.user_id, company_id) is True
    assert await resolver._cached_user_has_company(user.user_id, company_id) is False

    user.companies[company_id] = ["member"]
    await set_company_member_roles(
        authz=authz_service, company=company, user=user, roles=["member"]
    )

    assert await registry.is_revoked(user.user_id, company_id) is False
    # Тот же process-lifetime resolver: unrevoke восстанавливает доступ без смены instance.
    assert await resolver._cached_user_has_company(user.user_id, company_id) is True
