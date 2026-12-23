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
from tests.flows.fixtures.editor import EditorCode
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


@pytest.mark.parametrize("language", ["python"])
async def test_python_code_node_sync_create_send_and_list(
    sync_service,
    editor_code: EditorCode,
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
        "        name=args['name'],\n"
        "        namespace=args['namespace'],\n"
        "    )\n"
        '    channel_id = created["channel_id"]\n'
        "    await sync.send_message(\n"
        "        channel_id=channel_id,\n"
        "        text=args['text'],\n"
        "    )\n"
        "    listed = await sync.list_messages(channel_id=channel_id)\n"
        "    previews = [item.get('text_preview') or '' for item in listed['items']]\n"
        '    return {"channel_id": channel_id, "previews": previews}\n'
    )
    output = await editor_code.run(code, args={"name": channel_name, "namespace": namespace, "text": text})
    assert output["channel_id"]
    previews = output["previews"]
    assert isinstance(previews, list)
    assert any(text in str(preview) for preview in previews)
