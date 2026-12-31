"""Smoke: sync.* capabilities via capability-gateway + живой Sync."""

from __future__ import annotations

import httpx2
import pytest
from platform_sdk.actions import AgentClient
from platform_sdk.context_store import PlatformContext
from platform_sdk.errors import PlatformCliError
from platform_sdk.http import PlatformClient

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
)
from core.capabilities.sync_capabilities import SYNC
from core.clients.service_client import ServiceClientError
from core.clients.sync_client import SyncClient
from core.context.capability import capability_context
from core.worktracker.models import UserActor
from tests.capabilities.capability_language_helpers import assert_domain_methods
from tests.capabilities.requests_factory import namespace_execution
from tests.fixtures.auth import Principal
from tests.flows.fixtures.editor import EditorCode
from tests.realtime.contracts import CommandSession
from tests.sandbox.publication import SandboxActor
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


@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_sync_signed_session_loses_private_thread_after_removal(
    system_user2_id: str, unique_id: str, sandbox_client, worktracker_di, sync_client, auth_headers_company2,
    service_clients, auth_token_system_user2: str, app,
) -> None:
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    member = UserActor(user_id=system_user2_id)
    assert member.user_id != queue.owner_user_id
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=auth_headers_company2, json={"private": True},
    )).raise_for_status().json()["channel_id"]
    text = f"Private question {unique_id}"
    sent = await sync_client.post(
        f"/sync/api/v1/channels/{channel}/messages", headers=auth_headers_company2,
        json={"contents": [{"type": "text/plain", "data": {"body": text}, "order": 0}]},
    )
    root = sent.raise_for_status().json()
    request = CapabilityCallRequest(
        context=SandboxActor(system_user2_id, unique_id, ("sync.list_messages",), company_id="system").context(),
        name="sync.list_messages", kwargs={"channel_id": channel},
    )

    principal = Principal(auth_token_system_user2)
    assert principal.user_id == system_user2_id
    feed = f"/sync/api/v1/channels/{channel}/messages"

    async def expect_hidden(commands: CommandSession, api: AgentClient) -> None:
        with pytest.raises(PlatformCliError) as failure:
            await api.sync.list_messages(channel_id=channel)
        assert failure.value.error_code == "action_unavailable"
        assert text not in str(failure.value) and root["message_id"] not in str(failure.value)
        for verb, payload in (
            ("list", {"channel_id": channel}),
            ("locate", {"channel_id": channel, "message_id": root["message_id"]}),
        ):
            result = await commands.send(canonical_type=f"sync/messages/{verb}_requested", payload=payload)
            assert result["type"] == f"sync/messages/{verb}_failed"
            assert text not in str(result["payload"])
        read = await sync_client.get(feed, headers=principal.headers)
        assert read.status_code in (403, 404) and text not in read.text
        with pytest.raises(ServiceClientError) as denied:
            await sandbox_client.call(request)
        assert denied.value.status_code in (403, 404), denied.value
        assert text not in str(denied.value.response_text) and root["message_id"] not in str(denied.value.response_text)

    origin = "http://localhost"
    async with (
        CommandSession.shared(principal, service_clients) as commands,
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=origin) as http,
    ):
        context = PlatformContext("operator", origin, auth_token_system_user2, "system")
        api = AgentClient(PlatformClient(context, http=http, timeout=30))
        await expect_hidden(commands, api)
        await service.add_queue_member(
            company_id="system", work_queue_id=queue.work_queue_id, member=member, actor_user_id=queue.owner_user_id,
        )
        try:
            frame = await commands.send(canonical_type="sync/messages/list_requested", payload={"channel_id": channel})
            assert frame["type"] == "sync/messages/list_succeeded" and text in str(frame["payload"])
            messages = await api.sync.list_messages(channel_id=channel)
            assert any(row["message_id"] == root["message_id"] and text in row["text_preview"] for row in messages["items"])
            visible = await sandbox_client.call(request)
            assert any(row["message_id"] == root["message_id"] for row in visible.result["items"])
        finally:
            assert await service.remove_queue_member(
                company_id=queue.company_id, work_queue_id=queue.work_queue_id, member=member, actor_user_id=queue.owner_user_id,
            )
        await expect_hidden(commands, api)
