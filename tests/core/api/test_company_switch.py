"""The switch command owns both authorization and the destination hostname."""

import pytest
from httpx2 import AsyncClient

from core.models.identity_models import Company
from core.types import parse_json_object
from core.utils.tokens import get_token_service


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
async def test_switch_returns_the_authorized_company_on_both_services(
    frontend_client_http: AsyncClient, flows_client_http: AsyncClient, auth_token_company2: str,
) -> None:
    tokens = get_token_service()
    identity = tokens.validate_token(auth_token_company2)
    assert identity and identity.company_id
    company = await Company.get(identity.company_id)
    assert company and company.subdomain
    for base, client in (("frontend", frontend_client_http), ("flows", flows_client_http)):
        path = f"/{base}/api/auth/switch-company"
        headers = {"Authorization": f"Bearer {auth_token_company2}"}
        denied = await client.post(path, headers=headers, json={"company_id": "system"})
        assert denied.status_code == 403
        assert "auth_token" not in denied.cookies
        response = await client.post(path, headers=headers, json={"company_id": company.company_id})
        assert response.status_code == 200
        assert parse_json_object(response.content) == {
            "success": True, "company_id": company.company_id, "subdomain": company.subdomain,
        }
        issued = tokens.validate_token(response.cookies["auth_token"])
        assert issued and issued.user_id == identity.user_id and issued.company_id == company.company_id
        assert issued.roles == company.members[identity.user_id] == ["owner", "admin"]
        assert issued.session_id == identity.session_id
