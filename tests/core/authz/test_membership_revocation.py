"""Проверка отзыва для свежих и загруженных до исключения данных пользователя."""
from __future__ import annotations

import asyncio

import pytest

from core.authz import AuthzService
from core.identity.company_membership import (
    remove_company_membership,
    set_company_member_roles,
)
from core.identity.membership_revocation import get_membership_revocation_registry
from core.middleware.auth.company_resolver import CompanyResolver
from core.models.identity_models import Company, User
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.fixtures.auth import seed_membership

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.mark.asyncio
async def test_revocation_rejects_already_loaded_membership(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    """Проверка запроса, начатого до исключения из компании."""
    _ = frontend_di
    company, user, company_id = await seed_membership(authz_service, unique_id)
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
    company, user, company_id = await seed_membership(authz_service, unique_id)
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


@pytest.mark.asyncio
async def test_rejected_last_membership_removal_preserves_both_sides(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    _ = frontend_di
    company, user, company_id = await seed_membership(authz_service, unique_id)
    with pytest.raises(ValueError, match="has no companies after leaving"):
        await remove_company_membership(authz=authz_service, company=company, user=user)

    current_company = await Company.get(company_id)
    current_user = await User.get(user.user_id)
    assert current_company is not None and current_user is not None
    assert company.members == current_company.members == {user.user_id: ["member"]}
    assert user.companies == current_user.companies == {company_id: ["member"]}
    assert user.active_company_id == current_user.active_company_id == company_id
    assert not await get_membership_revocation_registry().is_revoked(user.user_id, company_id)


@pytest.mark.asyncio
async def test_parallel_membership_updates_keep_both_companies(
    authz_service: AuthzService,
    frontend_di,
    unique_id: str,
) -> None:
    _ = frontend_di
    first, user, company_id = await seed_membership(authz_service, unique_id)
    second = await Company.create(make_test_company(company_id=f"parallel-{unique_id}", subdomain=f"parallel-{unique_id}"))
    other_request = await User.get(user.user_id)
    assert other_request is not None
    await asyncio.gather(
        set_company_member_roles(authz=authz_service, company=first, user=user, roles=["viewer"]),
        set_company_member_roles(authz=authz_service, company=second, user=other_request, roles=["member"]),
    )
    current = await User.get(user.user_id)
    assert current is not None
    assert current.companies == {company_id: ["viewer"], second.company_id: ["member"]}
    assert current.active_company_id == company_id
    assert first.members[user.user_id] == ["viewer"]
    assert second.members[user.user_id] == ["member"]
