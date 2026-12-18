"""Проверка отзыва для свежих и загруженных до исключения данных пользователя."""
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

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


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
async def test_revocation_rejects_already_loaded_membership(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    """Проверка запроса, начатого до исключения из компании."""
    _ = frontend_di
    company, user, company_id = await _seed_membership(authz_service, unique_id)
    in_flight = await User.get(user.user_id)
    assert in_flight is not None
    assert await CompanyResolver.has_current_membership(in_flight, company_id) is True

    await remove_company_membership(
        authz=authz_service, company=company, user=user, allow_empty_companies=True
    )

    # реестр зафиксировал отзыв
    registry = get_membership_revocation_registry()
    assert await registry.is_revoked(user.user_id, company_id) is True
    assert company_id in in_flight.companies
    assert await CompanyResolver.has_current_membership(in_flight, company_id) is False
    current = await User.get(user.user_id)
    assert current and company_id not in current.companies
    assert await CompanyResolver.has_current_membership(current, company_id) is False


@pytest.mark.asyncio
async def test_remembership_clears_revocation(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    """Повторное добавление членства стирает revocation-факт — доступ восстанавливается."""
    _ = frontend_di
    company, user, company_id = await _seed_membership(authz_service, unique_id)
    assert await CompanyResolver.has_current_membership(user, company_id) is True
    await remove_company_membership(
        authz=authz_service, company=company, user=user, allow_empty_companies=True
    )
    registry = get_membership_revocation_registry()
    assert await registry.is_revoked(user.user_id, company_id) is True
    assert await CompanyResolver.has_current_membership(user, company_id) is False

    await set_company_member_roles(
        authz=authz_service, company=company, user=user, roles=["member"]
    )

    assert await registry.is_revoked(user.user_id, company_id) is False
    current = await User.get(user.user_id)
    assert current is not None
    assert await CompanyResolver.has_current_membership(current, company_id) is True
