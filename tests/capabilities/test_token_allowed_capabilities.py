"""Enforcement allowed_capabilities в capability execution token."""

from __future__ import annotations

import pytest

from core.capabilities.tokens import assert_capability_allowed
from core.clients.service_client import ServiceClientError
from tests.capabilities.requests_factory import capability_request, execution_claims


def test_assert_capability_allowed_empty_list_permits_all() -> None:
    claims = execution_claims(user_id="user", allowed_capabilities=[])
    assert_capability_allowed(claims, "files.create")


def test_assert_capability_allowed_denies_missing_capability() -> None:
    claims = execution_claims(user_id="user", allowed_capabilities=["files.create"])
    with pytest.raises(ValueError, match="Capability not allowed"):
        assert_capability_allowed(claims, "http.get")


@pytest.mark.asyncio
async def test_registry_call_denies_capability_not_in_token(sandbox_client, system_user_id: str) -> None:

    request = capability_request(
        "http.get", {"url": "https://example.com"}, user_id=system_user_id,
        allowed_capabilities=["files.create"],
    )
    with pytest.raises(ServiceClientError) as rejected:
        await sandbox_client.call(request)
    assert rejected.value.status_code == 403
    assert rejected.value.http_detail() == "Capability not allowed by execution token"
