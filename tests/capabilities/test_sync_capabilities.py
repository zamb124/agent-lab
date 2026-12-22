"""Smoke: sync.* capabilities via capability-gateway + живой Sync."""

from __future__ import annotations

import pytest

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
)
from core.capabilities.sync_capabilities import SYNC
from core.clients.sync_client import SyncClient
from core.context.capability import capability_context
from tests.capabilities.capability_language_helpers import assert_domain_methods
from tests.capabilities.requests_factory import namespace_execution
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("sync_service")]


async def test_sync_capabilities_cover_every_client_method(sdk_manifest: CapabilityManifest) -> None:
    assert_domain_methods(sdk_manifest, SYNC, SyncClient)


async def test_sync_capability_create_channel_send_and_list_messages(
    frontend_di,
    unique_id: str,
    sandbox_client,
) -> None:
    namespace = f"sync-cap-{unique_id}"
    await seed_namespace_via_repo(frontend_di, "system", namespace)

    context = namespace_execution(namespace=namespace)
    text = f"hello from capability {unique_id}"

    async with capability_context(context):
        created_response = await sandbox_client.call(
            CapabilityCallRequest(
                context=context,
                name="sync.create_channel",
                kwargs={
                    "type": "topic",
                    "name": f"cap_ch_{unique_id}",
                    "namespace": namespace,
                },
            )
        )
    assert created_response.status == "ok", created_response
    created = created_response.result
    assert isinstance(created, dict)
    channel_id = created.get("channel_id")
    assert isinstance(channel_id, str) and channel_id.strip()

    send_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="sync.send_message",
            kwargs={"channel_id": channel_id, "text": text},
        )
    )
    assert send_response.status == "ok", send_response

    listed_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="sync.list_messages",
            kwargs={"channel_id": channel_id},
        )
    )
    assert listed_response.status == "ok", listed_response
    listed = listed_response.result
    assert isinstance(listed, dict)
    items = listed.get("items")
    assert isinstance(items, list)
    previews = [
        str(item.get("text_preview") or "")
        for item in items
        if isinstance(item, dict)
    ]
    assert any(text in preview for preview in previews)


async def test_python_code_node_sync_create_send_and_list(
    sync_service,
    flows_client_http,
    auth_headers_system,
    unique_id: str, frontend_di,
) -> None:
    _ = sync_service
    namespace = f"sync-code-{unique_id}"
    await seed_namespace_via_repo(frontend_di, "system", namespace)
    channel_name = f"code_ch_{unique_id}"
    text = f"hello from code node {unique_id}"
    code = (
        "async def run(args, state):\n"
        "    created = await sync.create_channel(\n"
        '        type="topic",\n'
        f"        name={channel_name!r},\n"
        f"        namespace={namespace!r},\n"
        "    )\n"
        '    channel_id = created["channel_id"]\n'
        "    await sync.send_message(\n"
        "        channel_id=channel_id,\n"
        f"        text={text!r},\n"
        "    )\n"
        "    listed = await sync.list_messages(channel_id=channel_id)\n"
        "    previews = [item.get('text_preview') or '' for item in listed['items']]\n"
        '    return {"channel_id": channel_id, "previews": previews}\n'
    )
    response = await flows_client_http.post(
        "/flows/api/v1/code/execute",
        json={
            "node_type": "code",
            "node_config": {
                "node_type": "code",
                "language": "python",
                "code": code,
            },
            "state": {},
        },
        headers=auth_headers_system,
        timeout=180.0,
    )
    response.raise_for_status()
    body = response.json()
    assert body["success"] is True, body
    assert body["output_state"]["channel_id"]
    previews = body["output_state"]["previews"]
    assert isinstance(previews, list)
    assert any(text in str(preview) for preview in previews)
