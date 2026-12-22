"""Prod-like: integrations credentials — REST и `op_*` один handler."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from core.config import get_settings
from core.integrations.models import (
    IntegrationCredential,
    IntegrationCredentialRefPayload,
    IntegrationProvider,
)
from core.integrations.operations import (
    op_integrations_credentials_list,
    op_integrations_credentials_remove,
    op_integrations_workspace_company_get,
)
from core.websocket import EmptyPayload, WsCommandError
from tests.fixtures.auth import system_scope

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]


@pytest.fixture(autouse=True)
def credential_repository() -> None:
    shared_url = get_settings().database.shared_url
    if shared_url is None:
        raise RuntimeError("DATABASE__SHARED_URL обязателен для тестов integrations")


async def _insert_credential(
    *,
    credential_id: str,
    user_id: str,
    service: str,
) -> None:
    now = datetime.now(timezone.utc)
    await IntegrationCredential.upsert_by_credential_id(
        IntegrationCredential(
            credential_id=credential_id,
            company_id="system",
            user_id=user_id,
            provider=IntegrationProvider.GOOGLE,
            service=service,
            access_token=f"token-{credential_id}",
            refresh_token=f"refresh-{credential_id}",
            created_at=now,
            updated_at=now,
        )
    )


async def test_credentials_list_rest_match_op(
    flows_client: AsyncClient,
    auth_headers_system: dict[str, str],
    system_user_id: str,
    unique_id: str,
    di: FlowsDi,
) -> None:
    di = di
    service = f"svc-cmd-{unique_id}"
    await _insert_credential(
        credential_id=f"cred-cmd-{unique_id}",
        user_id=system_user_id,
        service=service,
    )
    http = await flows_client.get(
        "/flows/api/v1/integrations/credentials",
        headers=auth_headers_system,
    )
    assert http.status_code == 200, http.text
    with system_scope(system_user_id) as user:
        op_result = await op_integrations_credentials_list(
            EmptyPayload(),
            user=user,
            di=di,
        )
    assert op_result.model_dump(mode="json") == http.json()
    services = {item.service for item in op_result.items}
    assert service in services
    for item in op_result.items:
        assert "access_token" not in item.model_dump()


async def test_credentials_remove_missing_rest_match_op(
    flows_client: AsyncClient,
    auth_headers_system: dict[str, str],
    system_user_id: str,
    di: FlowsDi,
) -> None:
    di = di
    http = await flows_client.delete(
        "/flows/api/v1/integrations/credentials/google/missing-cmd",
        headers=auth_headers_system,
    )
    assert http.status_code == 404, http.text
    assert http.json()["error_code"] == "not_found"
    with system_scope(system_user_id) as user:
        with pytest.raises(WsCommandError) as exc_info:
            _ = await op_integrations_credentials_remove(
                IntegrationCredentialRefPayload(provider="google", service="missing-cmd"),
                user=user,
                di=di,
            )
    assert exc_info.value.code == "not_found"


async def test_workspace_company_get_rest_match_op(
    flows_client: AsyncClient,
    auth_headers_system: dict[str, str],
    system_user_id: str,
    di: FlowsDi,
) -> None:
    di = di
    http = await flows_client.get(
        "/flows/api/v1/integrations/credentials/google/workspace/company",
        headers=auth_headers_system,
    )
    assert http.status_code == 200, http.text
    with system_scope(system_user_id) as user:
        op_result = await op_integrations_workspace_company_get(
            EmptyPayload(),
            user=user,
            di=di,
        )
    assert op_result.model_dump(mode="json") == http.json()
