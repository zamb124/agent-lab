"""HTTP control-plane живых share-ссылок на сессию flow (реальная БД + короткие ссылки)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_api import FlowCreateRequest, FlowResponse
from apps.flows.src.services.flows_loader import FlowsLoader
from core.types import parse_json_object, require_json_array, require_json_object
from core.utils.tokens import TokenType, get_token_service
from tests.fixtures.auth import Principal
from tests.flows._flow_ui_session import start_text_session, text_message
from tests.flows.fixtures.shares import SHARE_HOST, SHARES, ShareFlow

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]

_SHARE_HEADERS = {**SHARE_HOST, "Origin": "http://linnex.io"}


def _code_from_share_url(share_url: str) -> str:
    if "/l/" not in share_url:
        raise AssertionError(f"expected /l/ in share_url: {share_url}")
    return share_url.rstrip("/").split("/l/")[-1]


async def _exchange(client: AsyncClient, grant_id: str) -> str:
    exchanged = await client.post(
        f"{SHARES}/exchange/{grant_id}",
        headers=_SHARE_HEADERS,
    )
    assert exchanged.status_code == 200, exchanged.text
    token = parse_json_object(exchanged.content)["token"]
    assert isinstance(token, str) and token
    return token


@pytest.mark.asyncio
@pytest.mark.sandbox_vm
async def test_flow_ui_shares_create_list_exchange_revoke_and_short_link(
    client: AsyncClient,
    frontend_client: AsyncClient,
    share_flow: ShareFlow,
) -> None:
    flow_id, context_id = share_flow
    await share_flow.assert_missing_session(client)
    await start_text_session(client, flow_id=flow_id, context_id=context_id)
    created = await share_flow.create(client, redacted_paths=["/secret"])
    grant_id, share_url = created.grant.grant_id, created.share_url
    assert "/l/" in share_url

    listed = await client.get(
        SHARES,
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
        f"{SHARES}/exchange/{grant_id}",
        headers={"Host": "linnex.io", "Origin": "https://evil.example"},
    )
    assert foreign_origin.status_code == 403, foreign_origin.text

    exchanged = await client.post(
        f"{SHARES}/exchange/{grant_id}",
        headers=_SHARE_HEADERS,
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
    redirect = await frontend_client.get(f"http://testserver/l/{code}", follow_redirects=False)
    assert redirect.status_code == 303, redirect.text
    location = redirect.headers.get("location")
    assert location is not None
    parsed = urlsplit(location)
    assert parsed.path == "/flow-session-share"
    assert f"grant={grant_id}" in (parsed.query or "")
    page = await frontend_client.get(
        f"http://testserver/flow-session-share?grant={grant_id}", follow_redirects=False
    )
    assert page.status_code == 200, page.text
    assert "platform-flow-ui" in page.text
    assert grant_id in page.text
    assert 'href="/static/core/assets/css/tokens.css"' in page.text

    revoked = await client.delete(f"{SHARES}/{grant_id}")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json() == {"status": "deleted", "grant_id": grant_id}

    listed_after = await client.get(
        SHARES,
        params={"flow_id": flow_id, "context_id": context_id},
    )
    assert listed_after.status_code == 200
    assert listed_after.json()["items"][0]["revoked_at"] is not None

    blocked = await client.post(
        f"{SHARES}/exchange/{grant_id}",
        headers=_SHARE_HEADERS,
    )
    assert blocked.status_code == 404, blocked.text

    missing = await client.delete(f"{SHARES}/{grant_id}")
    assert missing.status_code == 404, missing.text
    assert missing.json()["error_code"] == "not_found"


@pytest.mark.asyncio
async def test_live_grant_stops_when_interface_becomes_personal(
    client: AsyncClient,
    share_session: ShareFlow,
) -> None:
    """Смена версии блокирует и выданный токен, и повторный обмен ссылки."""
    flow_id, context_id = share_session
    url = f"/flows/api/v1/{flow_id}/interface"
    grant = (await share_session.create(client, "editor")).grant.grant_id
    token = await _exchange(client, grant)
    headers = {**_SHARE_HEADERS, "Authorization": f"Bearer {token}"}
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
        f"{SHARES}/exchange/{grant}", headers=_SHARE_HEADERS,
    )
    assert blocked.status_code == 404 and "token" not in blocked.json()
    revoke = await client.delete(f"{SHARES}/{grant}")
    assert revoke.status_code == 200 and revoke.json()["status"] == "deleted"


@pytest.mark.asyncio
async def test_flow_ui_share_editor_grant_authorizes_interaction(
    client: AsyncClient,
    auth_token_system: str,
    share_session: ShareFlow,
    di: FlowsDi,
) -> None:
    flow_id, context_id = share_session
    company_id = Principal(auth_token_system).company_id
    grant_id = (await share_session.create(client, "editor")).grant.grant_id
    grant = await di.flow_ui_share_service.authorize(
        grant_id=grant_id,
        company_id=company_id,
        flow_id=flow_id,
        context_id=context_id,
        require_editor=True,
    )
    assert grant.permission == "editor"

    viewer_grant_id = (await share_session.create(client, "viewer")).grant.grant_id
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
    share_session: ShareFlow,
) -> None:
    flow_id, context_id = share_session
    viewer_grant_id = (await share_session.create(client, "viewer")).grant.grant_id
    viewer_token = await _exchange(client, viewer_grant_id)
    viewer = await client.get(
        f"/flows/api/v1/{flow_id}/interface",
        headers={**_SHARE_HEADERS, "Authorization": f"Bearer {viewer_token}"},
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

    editor_grant_id = (await share_session.create(client, "editor")).grant.grant_id
    editor_token = await _exchange(client, editor_grant_id)
    editor = await client.get(
        f"/flows/api/v1/{flow_id}/interface",
        headers={**_SHARE_HEADERS, "Authorization": f"Bearer {editor_token}"},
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
        headers={**_SHARE_HEADERS, "Authorization": f"Bearer {editor_token}"},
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
        headers={**_SHARE_HEADERS, "Authorization": f"Bearer {viewer_token}"},
    )
    assert other_branch.status_code == 403, other_branch.text
