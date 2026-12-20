"""
Интеграционные тесты доступности companies API во всех сервисах.
"""


from __future__ import annotations

import pytest
from fastapi import HTTPException
from httpx2 import AsyncClient

from core.api.companies import CompanyMembershipResponse, build_my_companies_response
from core.models.identity_models import Company, User
from core.types import parse_json_object, require_json_array, require_json_object
from core.utils.tokens import get_token_service

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
]


async def test_launch_without_a_session_cannot_resolve_a_company(
    frontend_client: AsyncClient, flows_client: AsyncClient,
) -> None:
    for base, client in (("frontend", frontend_client), ("flows", flows_client)):
        response = await client.get(f"/{base}/api/auth/me?view=launch", follow_redirects=False)
        assert response.status_code == 401
        assert "auth_token" not in response.cookies


async def test_launch_uses_session_company_and_never_exports_profile(
    frontend_client: AsyncClient, flows_client: AsyncClient, auth_token_company2: str,
) -> None:
    identity = get_token_service().validate_token(auth_token_company2)
    assert identity
    company = await Company.get(identity.company_id)
    user = await User.get(identity.user_id)
    assert company and company.subdomain and user and company.company_id in user.companies
    headers = {"Authorization": f"Bearer {auth_token_company2}"}
    for base, client in (("frontend", frontend_client), ("flows", flows_client)):
        path = f"/{base}/api/auth/me"
        launch = await client.get(path + "?view=launch", headers=headers)
        assert launch.status_code == 200
        assert parse_json_object(launch.content) == {
            "user_id": identity.user_id,
            "company_id": identity.company_id,
            "subdomain": company.subdomain,
        }
        assert "auth_token" not in launch.cookies
        normal = await client.get(path, headers=headers)
        assert normal.status_code == 200
        profile = parse_json_object(normal.content)
        assert profile["user_id"] == identity.user_id and profile["company_id"] == identity.company_id
        assert isinstance(profile["can_admin"], bool) and "subdomain" not in profile
        companies = await client.get(f"/{base}/api/companies/me", headers=headers)
        assert companies.status_code == 200
        rows = [require_json_object(row) for row in require_json_array(parse_json_object(companies.content)["items"])]
        assert [row["company_id"] for row in rows] == list(user.companies)
        assert next(row for row in rows if row["company_id"] == company.company_id) == {
            "company_id": company.company_id, "name": company.name, "subdomain": company.subdomain,
            "role": user.companies[company.company_id], "is_active": company.company_id == user.active_company_id,
        }


async def test_company_directory_preserves_order_roles_and_rejects_missing_rows(
    frontend_client: AsyncClient, unique_id: str,
) -> None:
    uid = f"directory-{unique_id}"
    ids = [f"{tag}-{unique_id}" for tag in ("z", "a", "m")]
    user = User(user_id=uid, name="Mobile", emails=[f"{uid}@example.test"], companies={
        ids[0]: ["viewer"], ids[1]: ["admin"], ids[2]: ["developer"],
    }, active_company_id=ids[1])
    try:
        for key in reversed(ids):
            _ = await Company.set(Company(company_id=key, name=key.upper(), subdomain=key, members={uid: user.companies[key]}))
        _ = await User.set(user)
        token = get_token_service().create_token(uid, company_id=ids[0], roles=user.companies[ids[0]])
        headers = {"Authorization": f"Bearer {token}"}
        path = "/frontend/api/auth/me?view=launch"
        launch = await frontend_client.get(path, headers=headers)
        assert launch.status_code == 200
        assert parse_json_object(launch.content) == {"user_id": uid, "company_id": ids[0], "subdomain": ids[0]}
        assert await Company.directory_by_ids([]) == {}
        result = await build_my_companies_response(user=user)
        assert result.items == [
            CompanyMembershipResponse(company_id=key, name=key.upper(), role=user.companies[key],
                                      subdomain=key, is_active=key == ids[1])
            for key in ids
        ]
        entries = await Company.directory_by_ids(ids)
        assert set(entries) == set(ids)
        assert all(set(row.model_dump()) == {"company_id", "name", "subdomain"} for row in entries.values())
        assert await Company.delete_by_id(ids[1])
        with pytest.raises(HTTPException) as missing:
            _ = await build_my_companies_response(user=user)
        assert missing.value.status_code == 404
        user.companies.clear()
        user.active_company_id = ""
        _ = await User.set(user)
        launch = await frontend_client.get(path, headers=headers)
        # The middleware rejects the old token before auth/me for a revoked active company.
        assert launch.status_code == 403
        assert "subdomain" not in parse_json_object(launch.content)
        assert "auth_token" not in launch.cookies
        assert (await build_my_companies_response(user=user)).items == []
    finally:
        _ = await User.delete_by_id(uid)
        for key in ids:
            _ = await Company.delete_by_id(key)
