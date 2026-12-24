"""A member reads all platform accounts. The response is never scoped by input."""

import pytest
from httpx2 import AsyncClient

from core.ai.providers import OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
from core.search.providers import SEARCH_ACCOUNTS


@pytest.mark.asyncio
async def test_system_member_reads_provider_balances(
    frontend_client: AsyncClient, auth_headers_company2, auth_headers_system_user2, auth_headers_company2_user2,
) -> None:
    path = "/frontend/api/settings/provider-balances"
    denied = await frontend_client.get(path, headers=auth_headers_company2_user2, params={"company_id": "system"})
    assert denied.status_code == 403
    own = await frontend_client.get(path, headers=auth_headers_company2, params={"company_id": "system"})
    assert own.status_code == 200 and own.json()["items"] == []
    for headers, allowed in ((auth_headers_company2, True), (auth_headers_company2_user2, False)):
        settings = await frontend_client.get("/frontend/api/settings/company", headers=headers)
        assert settings.json()["can_view_provider_balances"] is allowed
    response = await frontend_client.get(path, headers=auth_headers_system_user2)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    rows = response.json()["items"]
    assert [row["provider"] for row in rows] == [*OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER, *SEARCH_ACCOUNTS]
    assert all(set(row) == {"provider", "label", "capability", "group", "status", "balance", "checked_at", "measured_at"} for row in rows)
