"""REST API secrets-сервиса: CRUD, версионирование, маскирование, access policy."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.pagination import OffsetPage
from core.secrets.models import (
    VariableResolveRequest,
    VariableResolveResponse,
    VariableWriteRequest,
)
from core.variables.models import (
    PlatformVariable,
    ResolvedVariable,
    ScopeCondition,
    ScopeField,
    ScopeOp,
    VariableScopeOverride,
    VariableValueKind,
    VariableValuePayload,
    VariableValueSpec,
)
from tests.fixtures.variables_helpers import (
    SECRETS_API_PREFIX,
    static_variable_write_payload,
    upsert_static_variable_via_secrets_http,
)


@pytest.mark.asyncio
async def test_upsert_and_get_static_variable(secrets_client: AsyncClient, unique_id: str) -> None:
    variable_key = f"test_static_{unique_id}"
    created = PlatformVariable.model_validate(
        await upsert_static_variable_via_secrets_http(secrets_client, variable_key, "hello")
    )
    assert created.variable_key == variable_key
    assert created.version == 1
    assert created.payload.base.value == "hello"

    get_resp = await secrets_client.get(f"{SECRETS_API_PREFIX}/variables/{variable_key}")
    assert get_resp.status_code == 200
    fetched = PlatformVariable.model_validate_json(get_resp.content)
    assert fetched.payload.base.value == "hello"


@pytest.mark.asyncio
async def test_secret_masked_in_api_responses(secrets_client: AsyncClient, unique_id: str) -> None:
    variable_key = f"test_secret_{unique_id}"
    secret_value = f"super-secret-{unique_id}"
    created = PlatformVariable.model_validate(
        await upsert_static_variable_via_secrets_http(
            secrets_client, variable_key, secret_value, secret=True, scope="agent"
        )
    )
    assert created.secret is True
    assert created.payload.base.value is None

    get_resp = await secrets_client.get(f"{SECRETS_API_PREFIX}/variables/{variable_key}")
    assert get_resp.status_code == 200
    assert PlatformVariable.model_validate_json(get_resp.content).payload.base.value is None

    listed = None
    offset = 0
    while listed is None:
        list_resp = await secrets_client.get(
            f"{SECRETS_API_PREFIX}/variables",
            params={"limit": 1000, "offset": offset},
        )
        assert list_resp.status_code == 200
        items = OffsetPage[PlatformVariable].model_validate_json(list_resp.content).items
        listed = next((item for item in items if item.variable_key == variable_key), None)
        if len(items) < 1000:
            break
        offset += 1000
    assert listed is not None
    assert listed.payload.base.value is None


async def _resolve_secret(client: AsyncClient, key: str) -> ResolvedVariable:
    response = await client.post(
        f"{SECRETS_API_PREFIX}/variables/resolve",
        json=VariableResolveRequest().model_dump(mode="json"),
    )
    assert response.status_code == 200
    bundle = VariableResolveResponse.model_validate_json(response.content)
    (item,) = [item for item in bundle.items if item.variable_key == key]
    assert item.secret is True
    return item


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scope", "expected_scope", "member_access"),
    [(None, "user", False), ("user", "user", False), ("agent", "agent", True)],
    ids=["private-by-default", "owner-only", "company-shared"],
)
async def test_secret_resolution_by_executor(
    secrets_client: AsyncClient,
    secrets_client_user2: AsyncClient,
    unique_id: str,
    scope: str | None,
    expected_scope: str,
    member_access: bool,
) -> None:
    """Владелец и коллега читают одну версию через независимые сессии компании."""
    key = f"scope_{unique_id}"
    value = f"fixture-{unique_id}"
    created = await upsert_static_variable_via_secrets_http(
        secrets_client, key, value, secret=True, scope=scope
    )
    assert created["payload"]["base"]["value"] is None
    owner = await _resolve_secret(secrets_client, key)
    member = await _resolve_secret(secrets_client_user2, key)

    assert owner.scope == member.scope == expected_scope
    assert owner.version == member.version == created["version"]
    assert owner.resolvable is True and owner.payload is not None
    assert owner.payload.base.value == value
    assert member.resolvable is member_access
    assert member.payload == (owner.payload if member_access else None)


@pytest.mark.asyncio
async def test_same_secret_key_keeps_independent_company_versions(
    secrets_client: AsyncClient, secrets_client_company2: AsyncClient, unique_id: str
) -> None:
    """Обновление общего секрета A не меняет одноимённый секрет и версию B."""
    key = f"versions_{unique_id}"
    for client, label, version in (
        (secrets_client, "a", 1),
        (secrets_client_company2, "b", 1),
        (secrets_client, "a", 2),
    ):
        created = await upsert_static_variable_via_secrets_http(
            client, key, f"{label}-{version}-{unique_id}", secret=True, scope="agent"
        )
        assert created["version"] == version
        assert created["payload"]["base"]["value"] is None

    for client, label, version in ((secrets_client_company2, "b", 1), (secrets_client, "a", 2)):
        item = await _resolve_secret(client, key)
        assert item.resolvable and item.payload is not None
        assert item.version == version
        assert item.payload.base.value == f"{label}-{version}-{unique_id}"
        history = await client.get(f"{SECRETS_API_PREFIX}/variables/{key}/versions")
        assert history.status_code == 200
        page = OffsetPage[PlatformVariable].model_validate_json(history.content)
        assert page.total == version
        assert [row.version for row in page.items] == list(range(version, 0, -1))
        assert all(row.secret and row.payload.base.value is None for row in page.items)


@pytest.mark.asyncio
async def test_resolve_rejects_executor_delegation_payload(secrets_client: AsyncClient) -> None:
    """Abuse-gate: wire не выражает executor-идентичность — подача user_id отвергается схемой.

    До hardening клиентский user_id клался в ResolutionContext как есть: любой viewer
    резолвил чужие user-scope секреты подменой. Теперь поле не существует по построению.
    """
    resp = await secrets_client.post(
        f"{SECRETS_API_PREFIX}/variables/resolve",
        json={"user_id": "victim-user-id", "namespace": None, "channel": None},
    )
    assert resp.status_code in (400, 422), (
        f"wire принял executor delegation: {resp.status_code} {resp.text[:200]}"
    )


@pytest.mark.asyncio
async def test_override_never_expands_scope_gate(
    secrets_client: AsyncClient, secrets_client_user2: AsyncClient, unique_id: str
) -> None:
    """Условие на компанию выбирает значение только после допуска исполнителя."""
    variable_key = f"test_gate_{unique_id}"
    payload = VariableWriteRequest(
        variable_key=variable_key,
        secret=True,
        scope="user",
        payload=VariableValuePayload(
            base=VariableValueSpec(value_kind=VariableValueKind.STATIC, value=f"base-{unique_id}"),
            scopes=[
                VariableScopeOverride(
                    value_kind=VariableValueKind.STATIC,
                    value=f"override-{unique_id}",
                    priority=10,
                    match=[ScopeCondition(field=ScopeField.COMPANY_ID, op=ScopeOp.EXISTS)],
                )
            ],
        ),
    )
    create_resp = await secrets_client.post(f"{SECRETS_API_PREFIX}/variables", json=payload.model_dump(mode="json"))
    assert create_resp.status_code == 200

    owner = await _resolve_secret(secrets_client, variable_key)
    member = await _resolve_secret(secrets_client_user2, variable_key)
    assert owner.resolvable is True and owner.payload == payload.payload
    assert member.resolvable is False and member.payload is None


@pytest.mark.asyncio
async def test_delete_variable(secrets_client: AsyncClient, unique_id: str) -> None:
    variable_key = f"test_delete_{unique_id}"
    _ = await upsert_static_variable_via_secrets_http(secrets_client, variable_key, "x")
    delete_resp = await secrets_client.delete(f"{SECRETS_API_PREFIX}/variables/{variable_key}")
    assert delete_resp.status_code == 200
    get_resp = await secrets_client.get(f"{SECRETS_API_PREFIX}/variables/{variable_key}")
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_public_flag_rejected_on_wire(secrets_client: AsyncClient, unique_id: str) -> None:
    """Удалённое поле public отклоняется при проверке схемы."""
    body = static_variable_write_payload(f"test_public_removed_{unique_id}", "hello")
    body["public"] = True
    response = await secrets_client.post(f"{SECRETS_API_PREFIX}/variables", json=body)
    assert response.status_code == 422

