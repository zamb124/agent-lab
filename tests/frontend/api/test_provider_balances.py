"""A member reads all platform accounts. The response is never scoped by input."""

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.ai.providers import OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
from core.config.models import CloudRuFoundationConfig
from core.search.providers import SEARCH_ACCOUNTS
from tests.fixtures.auth import seed_principal


@pytest.mark.asyncio
async def test_system_member_reads_provider_balances(
    frontend_client: AsyncClient, frontend_di: FrontendDi, auth_headers_system_user2: dict[str, str], unique_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = await seed_principal(frontend_di, unique_id=unique_id)
    member = await seed_principal(
        frontend_di, unique_id=f"member-{unique_id}", company_id=owner.company_id, roles=["member"],
    )
    path = "/frontend/api/settings/provider-balances"
    denied = await frontend_client.get(path, headers=member.headers, params={"company_id": "system"})
    assert denied.status_code == 403
    own = await frontend_client.get(path, headers=owner.headers, params={"company_id": "system"})
    assert own.status_code == 200 and own.json()["items"] == []
    for headers, allowed in ((owner.headers, True), (member.headers, False)):
        settings = await frontend_client.get("/frontend/api/settings/company", headers=headers)
        assert settings.json()["can_view_provider_balances"] is allowed
    monkeypatch.setattr(frontend_di.llm, "cloud_ru", CloudRuFoundationConfig(api_key="test-manual-platform-key"))
    response = await frontend_client.get(path, headers=auth_headers_system_user2)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    rows = response.json()["items"]
    assert [row["provider"] for row in rows] == [*OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER, *SEARCH_ACCOUNTS]
    assert all(set(row) == {"provider", "label", "capability", "group", "status", "balance", "checked_at", "measured_at"} for row in rows)
    assert "test-manual-platform-key" not in response.text
    manual = next(row for row in rows if row["provider"] == "cloud_ru")
    assert manual["status"] == "unsupported" and manual["balance"] is None
    monkeypatch.setattr(frontend_di.llm, "cloud_ru", None)
    disconnected = await frontend_client.get(path, headers=auth_headers_system_user2)
    assert next(row for row in disconnected.json()["items"] if row["provider"] == "cloud_ru")["status"] == "not_configured"
