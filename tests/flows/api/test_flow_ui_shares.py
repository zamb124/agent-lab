"""HTTP control-plane живых share-ссылок на сессию flow (реальная БД + короткие ссылки)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_api import FlowCreateRequest, FlowResponse
from apps.flows.src.services.flows_loader import FlowsLoader
from core.types import parse_json_object, require_json_array, require_json_object
from core.utils.tokens import TokenType, get_token_service
from tests.flows._flow_ui_session import start_text_session, text_message
from tests.flows.a2a_conformance.helpers.flows import create_echo_flow, delete_flow

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]

_SHARE_HOST_HEADERS = {"Host": "linnex.io"}
_SHARE_EXCHANGE_HEADERS = {"Host": "linnex.io", "Origin": "http://linnex.io"}
_SHARE_VIEW_HEADERS = {"Host": "linnex.io", "Origin": "http://linnex.io"}


def _code_from_share_url(share_url: str) -> str:
    if "/l/" not in share_url:
        raise AssertionError(f"expected /l/ in share_url: {share_url}")
    return share_url.rstrip("/").split("/l/")[-1]


def _token_scope(auth_token: str) -> tuple[str, str]:
    token_data = get_token_service().validate_token(auth_token)
    if token_data is None:
        raise AssertionError("auth token must validate")
    return token_data.user_id, token_data.company_id


async def _create_share(
    client: AsyncClient,
    *,
    flow_id: str,
    context_id: str,
    permission: str,
    redacted_paths: list[str] | None = None,
) -> tuple[str, str]:
    created = await client.post(
        "/flows/api/v1/flow-ui/shares",
        headers=_SHARE_HOST_HEADERS,
        json={
            "flow_id": flow_id,
            "context_id": context_id,
            "permission": permission,
            "redacted_paths": redacted_paths or [],
            "expires_in_seconds": 300,
        },
    )
    assert created.status_code == 200, created.text
    body = parse_json_object(created.content)
    grant_id = require_json_object(body["grant"])["grant_id"]
    share_url = body["share_url"]
    assert isinstance(grant_id, str) and grant_id
    assert isinstance(share_url, str) and share_url
    return grant_id, share_url


async def _exchange(client: AsyncClient, grant_id: str) -> str:
    exchanged = await client.post(
        f"/flows/api/v1/flow-ui/shares/exchange/{grant_id}",
        headers=_SHARE_EXCHANGE_HEADERS,
    )
    assert exchanged.status_code == 200, exchanged.text
    token = parse_json_object(exchanged.content)["token"]
    assert isinstance(token, str) and token
    return token


@pytest.mark.asyncio
async def test_flow_ui_shares_create_list_exchange_revoke_and_short_link(
    client: AsyncClient,
    frontend_app: FastAPI,
    unique_id: str,
) -> None:
    flow_id = f"share_api_{unique_id}"
    context_id = f"ctx-api-{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        missing_session = await client.post(
            "/flows/api/v1/flow-ui/shares",
            headers=_SHARE_HOST_HEADERS,
            json={"flow_id": flow_id, "context_id": context_id, "permission": "viewer"},
        )
        assert missing_session.status_code == 409, missing_session.text
        assert missing_session.json()["error_code"] == "conflict"

        await start_text_session(client, flow_id=flow_id, context_id=context_id)
        grant_id, share_url = await _create_share(
            client,
            flow_id=flow_id,
            context_id=context_id,
            permission="viewer",
            redacted_paths=["/secret"],
        )
        assert "/l/" in share_url

        listed = await client.get(
            "/flows/api/v1/flow-ui/shares",
            params={"flow_id": flow_id, "context_id": context_id},
        )
        assert listed.status_code == 200, listed.text
        listed_items = require_json_array(parse_json_object(listed.content)["items"])
        assert len(listed_items) == 1
        listed_grant = require_json_object(listed_items[0])
        assert listed_grant["grant_id"] == grant_id
        assert listed_grant["permission"] == "viewer"
        assert listed_grant["redacted_paths"] == ["/secret"]
        assert listed_grant["branch_id"] == "default"

        foreign_origin = await client.post(
            f"/flows/api/v1/flow-ui/shares/exchange/{grant_id}",
            headers={"Host": "linnex.io", "Origin": "https://evil.example"},
        )
        assert foreign_origin.status_code == 403, foreign_origin.text

        exchanged = await client.post(
            f"/flows/api/v1/flow-ui/shares/exchange/{grant_id}",
            headers=_SHARE_EXCHANGE_HEADERS,
        )
        assert exchanged.status_code == 200, exchanged.text
        token_payload = parse_json_object(exchanged.content)
        assert token_payload["token_type"] == "Bearer"
        assert token_payload["permission"] == "viewer"
        assert token_payload["flow_id"] == flow_id
        assert token_payload["branch_id"] == "default"
        assert token_payload["context_id"] == context_id
        assert token_payload["redacted_paths"] == ["/secret"]
        token = token_payload["token"]
        assert isinstance(token, str) and token
        token_data = get_token_service().validate_token(token)
        assert token_data is not None
        assert token_data.token_type == TokenType.FLOW_UI_SHARE
        assert token_data.metadata["flow_ui_share_grant_id"] == grant_id

        code = _code_from_share_url(share_url)
        transport = ASGITransport(app=frontend_app)
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
            follow_redirects=False,
            headers={"Host": "testserver"},
        ) as frontend:
            redirect = await frontend.get(f"/l/{code}")
            assert redirect.status_code == 303, redirect.text
            location = redirect.headers.get("location")
            assert location is not None
            parsed = urlsplit(location)
            assert parsed.path == "/flow-session-share"
            assert f"grant={grant_id}" in (parsed.query or "")
            page = await frontend.get(f"/flow-session-share?grant={grant_id}")
            assert page.status_code == 200, page.text
            assert "platform-flow-ui" in page.text
            assert grant_id in page.text
            assert 'href="/static/core/assets/css/tokens.css"' in page.text

        revoked = await client.delete(f"/flows/api/v1/flow-ui/shares/{grant_id}")
        assert revoked.status_code == 200, revoked.text
        assert revoked.json() == {"status": "deleted", "grant_id": grant_id}

        listed_after = await client.get(
            "/flows/api/v1/flow-ui/shares",
            params={"flow_id": flow_id, "context_id": context_id},
        )
        assert listed_after.status_code == 200
        assert listed_after.json()["items"][0]["revoked_at"] is not None

        blocked = await client.post(
            f"/flows/api/v1/flow-ui/shares/exchange/{grant_id}",
            headers=_SHARE_EXCHANGE_HEADERS,
        )
        assert blocked.status_code == 404, blocked.text

        missing = await client.delete(f"/flows/api/v1/flow-ui/shares/{grant_id}")
        assert missing.status_code == 404, missing.text
        assert missing.json()["error_code"] == "not_found"
    finally:
        await delete_flow(client, flow_id)


@pytest.fixture
async def share_session(client: AsyncClient, unique_id: str) -> AsyncIterator[tuple[str, str]]:
    """Готовый диалог с завершённым ходом в реальной песочнице."""
    flow_id = f"share_session_{unique_id}"
    context_id = f"ctx-{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        await start_text_session(client, flow_id=flow_id, context_id=context_id)
        yield flow_id, context_id
    finally:
        await delete_flow(client, flow_id)


@pytest.mark.asyncio
async def test_live_grant_stops_when_interface_becomes_personal(
    client: AsyncClient,
    share_session: tuple[str, str],
) -> None:
    """Смена версии блокирует и выданный токен, и повторный обмен ссылки."""
    flow_id, context_id = share_session
    url = f"/flows/api/v1/{flow_id}/interface"
    grant, _ = await _create_share(client, flow_id=flow_id, context_id=context_id, permission="editor")
    token = await _exchange(client, grant)
    headers = {**_SHARE_VIEW_HEADERS, "Authorization": f"Bearer {token}"}
    before = await client.get(url, headers=headers)
    assert before.status_code == 200 and before.json()["viewer"]["can_interact"] is True
    config_url = f"/flows/api/v1/flows/{flow_id}"
    config = await client.get(config_url)
    assert config.status_code == 200, config.text
    original = FlowResponse.model_validate_json(config.content)
    refused = await client.post(
        config_url + "/reload-from-bundle", json={"bundle_id": "return_support", "name": flow_id},
    )
    assert refused.status_code == 409 and refused.json()["error_code"] == "flow_bundle_modified"
    unchanged = await client.get(url, headers=headers)
    assert unchanged.status_code == 200 and unchanged.json()["viewer"]["can_interact"] is True

    # Владелец явно меняет только интерфейс. Проверка base_version ловит скрытую запись при отказе.
    root = Path(__file__).resolve().parents[3] / "apps/flows"
    loader = FlowsLoader(bundles_dir=root / "bundles", registry_path=root / "registry.yaml")
    support = await loader.build_flow_bundle_config("return_support")
    assert support
    update = FlowCreateRequest.model_validate_json(config.content)
    update.interface = support.interface
    update.base_version = original.version
    changed = await client.put(config_url, json=update.model_dump(mode="json"))
    assert changed.status_code == 200, changed.text
    assert FlowResponse.model_validate_json(changed.content).version != original.version
    owner = await client.get(url)
    assert owner.status_code == 200 and owner.json()["viewer"]["can_share"] is False
    denied = await client.get(url, headers=headers)
    assert denied.status_code == 403 and denied.json()["error_code"] == "forbidden"
    blocked = await client.post(
        f"/flows/api/v1/flow-ui/shares/exchange/{grant}", headers=_SHARE_EXCHANGE_HEADERS,
    )
    assert blocked.status_code == 404 and "token" not in blocked.json()
    revoke = await client.delete(f"/flows/api/v1/flow-ui/shares/{grant}")
    assert revoke.status_code == 200 and revoke.json()["status"] == "deleted"


@pytest.mark.asyncio
async def test_flow_ui_share_editor_grant_authorizes_interaction(
    client: AsyncClient,
    auth_token_system: str,
    share_session: tuple[str, str],
    di: FlowsDi,
) -> None:
    flow_id, context_id = share_session
    _, company_id = _token_scope(auth_token_system)
    grant_id, _ = await _create_share(
        client, flow_id=flow_id, context_id=context_id, permission="editor"
    )
    grant = await di.flow_ui_share_service.authorize(
        grant_id=grant_id,
        company_id=company_id,
        flow_id=flow_id,
        context_id=context_id,
        require_editor=True,
    )
    assert grant.permission == "editor"

    viewer_grant_id, _ = await _create_share(
        client, flow_id=flow_id, context_id=context_id, permission="viewer"
    )
    with pytest.raises(PermissionError):
        _ = await di.flow_ui_share_service.authorize(
            grant_id=viewer_grant_id,
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
            require_editor=True,
        )


@pytest.mark.asyncio
async def test_flow_ui_share_token_interface_follows_permission(
    client: AsyncClient,
    share_session: tuple[str, str],
) -> None:
    flow_id, context_id = share_session
    viewer_grant_id, _ = await _create_share(
        client, flow_id=flow_id, context_id=context_id, permission="viewer"
    )
    viewer_token = await _exchange(client, viewer_grant_id)
    viewer = await client.get(
        f"/flows/api/v1/{flow_id}/interface",
        headers={**_SHARE_VIEW_HEADERS, "Authorization": f"Bearer {viewer_token}"},
    )
    assert viewer.status_code == 200, viewer.text
    body = parse_json_object(viewer.content)
    assert body["viewer"] == {
        "can_edit_flow": False,
        "can_interact": False,
        "can_share": False,
        "auth_mode": "share",
    }
    assert body["capabilities"] == {"cancel": False, "files": False, "voice": False, "model_selection": False}
    assert require_json_object(body["document"])["start_page_id"]
    assert body["flow_id"] == flow_id

    editor_grant_id, _ = await _create_share(
        client, flow_id=flow_id, context_id=context_id, permission="editor"
    )
    editor_token = await _exchange(client, editor_grant_id)
    editor = await client.get(
        f"/flows/api/v1/{flow_id}/interface",
        headers={**_SHARE_VIEW_HEADERS, "Authorization": f"Bearer {editor_token}"},
    )
    assert editor.status_code == 200, editor.text
    editor_body = parse_json_object(editor.content)
    editor_viewer = require_json_object(editor_body["viewer"])
    capabilities = require_json_object(editor_body["capabilities"])
    assert editor_viewer["can_interact"] is True
    assert editor_viewer["can_edit_flow"] is False
    assert editor_viewer["can_share"] is False
    assert editor_viewer["auth_mode"] == "share"
    assert capabilities["model_selection"] is False
    assert capabilities["cancel"] is True
    assert capabilities["files"] is False
    denied = await client.post(
        f"/flows/api/v1/{flow_id}",
        headers={**_SHARE_VIEW_HEADERS, "Authorization": f"Bearer {editor_token}"},
        json={
            "jsonrpc": "2.0", "id": "selection", "method": "SendMessage",
            "params": {
                "message": text_message(context_id=context_id, text="Hello"),
                "metadata": {"llm_selection": {"provider": "openai", "model": "unavailable-model"}},
            },
        },
    )
    assert denied.json()["error"]["message"] == "Model selection is not permitted for this session"

    other_branch = await client.get(
        f"/flows/api/v1/{flow_id}/interface",
        params={"branch_id": "other"},
        headers={**_SHARE_VIEW_HEADERS, "Authorization": f"Bearer {viewer_token}"},
    )
    assert other_branch.status_code == 403, other_branch.text
