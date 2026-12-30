"""Private Sync question → Worktracker → Realtime → sandbox provider → the exact reply."""

import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from apps.sync.models.message import SyncMessage
from apps.sync.models.threads import SyncThread
from apps.worktracker.di import WorktrackerDi
from core.config import get_settings
from core.events.contract import PLATFORM_EVENTS_STREAM, PlatformEvent
from core.events.redis_client import require_platform_events_redis
from core.push.channels import get_push_channels
from core.push.delivery import PushReceipt
from core.types import require_json_object
from core.utils.tokens import get_token_service
from tests.core.push.receipts import require_provider_acceptance
from tests.realtime.centrifugo_ws import connect_centrifugo, wait_platform_event
from tests.realtime.flow_notifications import private_snapshot
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.company_scenario import PRIMARY, CompanyTraffic, chat, member, registered_device
from tests.ui.e2e.flows_e2e_helpers import flows_doc_flow_id
from tests.ui.e2e.ios_webview import IOSDevice
from tests.ui.e2e.mobile_session import (
    SECOND_ORIGIN,
    SHELL_ORIGIN,
    gateway,
    native_device,
    native_flow,
    open_session,
    open_view,
)
from tests.ui.e2e.native_company import stop_for_push
from tests.ui.harness import AppUI


async def _await_redelivery(event: PlatformEvent) -> None:
    """Observe the real consumer reclaiming an unacknowledged push, without acknowledging it."""
    bus = require_platform_events_redis()
    reader = bus.open_reader()
    cursor = f"{event.meta.ts - 5000}-0"
    try:
        async with asyncio.timeout(50):
            while True:
                batch = await reader.xread({PLATFORM_EVENTS_STREAM: cursor}, count=100, block=500)
                for _, entries in batch:
                    for cursor, fields in entries:
                        if PlatformEvent.model_validate_json(fields["event"]).event_id != event.event_id:
                            continue
                        while True:
                            pending = await reader.xpending_range(PLATFORM_EVENTS_STREAM, "realtime", cursor, cursor, 1)
                            if pending and int(pending[0]["times_delivered"]) >= 2:
                                return
                            await asyncio.sleep(.1)
    finally:
        await reader.aclose()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.usefixtures("worktracker_http_service", "_ui_secondary_resources")
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.timeout(360)
async def test_private_support_reply_on_device(
    flows_ui: AppUI, frontend_ui: AppUI, sync_ui: AppUI, unique_id: str, tmp_path: Path,
    frontend_di: FrontendDi, worktracker_di: WorktrackerDi, sync_client_http: AsyncClient,
    realtime_client_http: AsyncClient, auth_token_system_user2: str,
) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    device = native_device(directory, "linnex", SECOND_ORIGIN, SHELL_ORIGIN)
    assert isinstance(device, (IOSDevice, AndroidDevice))
    assert get_settings().push.apns_use_sandbox and not os.environ.get("PUSH_TEST_FCM_FILE")
    assert os.environ["LINNEX_SIM_PUSH"] == ("fcm" if isinstance(device, AndroidDevice) else "apns")
    flow_id = flows_doc_flow_id("native", unique_id)
    traffic = CompanyTraffic(product="linnex")
    out = Path(os.environ.get("LINNEX_PUSH_EVIDENCE", str(tmp_path)))
    support = "/sync/api/v1/support"
    async with (
        member(frontend_di, unique_id, PRIMARY) as token,
        gateway(directory, frontend_ui, flows_ui, flow_id, traffic, sync=sync_ui) as (_, flows),
        native_flow(device, flows, flow_id, token, bundle_id="policy_reader"),
    ):
        pid, view = await open_session(device, flow_id, token, entry=SHELL_ORIGIN)
        try:
            first = await chat(view)
            assert first["companyId"] == PRIMARY
            customer = str(first["userId"])
            subscription = await registered_device(device, view, customer)
            assert get_push_channels().channel_for(subscription)
        finally:
            await view.close()
        headers = {"Authorization": f"Bearer {token}"}
        channel = (await sync_client_http.post(
            f"{support}/resolve", headers=headers, json={"private": True},
        )).raise_for_status().json()
        assert channel["support_requester_id"] == customer and channel["company_id"] == PRIMARY
        path = f"/sync/api/v1/channels/{channel['channel_id']}/messages"
        secret = "Private-" + uuid4().hex
        content = [{"type": "text/plain", "order": 0, "data": {"body": secret}}]
        root = (await sync_client_http.post(
            path, headers=headers, json={"contents": content, "local_id": uuid4().hex},
        )).raise_for_status().json()
        thread = root["support_thread_id"]
        service = worktracker_di.work_item_service
        owner = (await service.ensure_support_queue()).owner_user_id
        operator = {"Authorization": "Bearer " + get_token_service().create_token(owner, company_id="system")}
        item = (await sync_client_http.post(
            f"{support}/desk", headers=operator, json={"thread_id": thread},
        )).raise_for_status().json()
        _ = await service.claim(company_id="system", work_item_id=item["work_item_id"], user_id=owner)
        await stop_for_push(device)
        screenshot = out / "support-banner.png"
        title, body = "Поддержка", "Новый ответ на ваш вопрос"
        banner = (device.banner(screenshot, title=title, body=body) if isinstance(device, AndroidDevice)
                  else device.banner(screenshot))
        async def verify_reply(answer: str) -> None:
            current = (await sync_client_http.post(
                f"{support}/desk", headers=operator, json={"thread_id": thread},
            )).raise_for_status().json()
            assert current["work_item_id"] == item["work_item_id"] and current["claimed_by_user_id"] == owner
            assert not current["confirming"]
            question = await SyncThread.get(thread)
            assert question and question.support_state == "blocked"
            assert await SyncMessage.objects.filter(thread_id=thread).count() == 1
            reply = await SyncMessage.get(answer)
            assert reply and reply.thread_id == thread and reply.support_team_reply and not reply.deleted_at

        async with connect_centrifugo(token) as socket:
            # The first delivery has a malformed registration, never another device's token.
            endpoint = subscription.endpoint
            subscription.endpoint = endpoint.partition(":")[0] + ":invalid-" + uuid4().hex
            _ = await subscription.save()
            try:
                response = await sync_client_http.post(path, headers=operator, json={
                    "local_id": uuid4().hex, "thread_id": thread, "contents": content,
                    "reply_decision": {"after_message_id": root["message_id"], "action": "wait"},
                })
                answer = response.raise_for_status().json()["message_id"]
                frame = await wait_platform_event(
                    socket, type_="notify/sync/sync_new_message_received", where={"title": title}, timeout=30,
                )
                event = PlatformEvent.model_validate(frame)
                await _await_redelivery(event)
                receipt = PushReceipt(event.event_id, subscription.push_subscription_id)
                assert await receipt.outcome(frontend_di.redis_client) is None
                await verify_reply(answer)
                async with banner:
                    subscription.endpoint = endpoint
                    _ = await subscription.save()
                    await require_provider_acceptance(
                        frontend_di.redis_client, event.event_id, subscription.push_subscription_id, timeout=50,
                    )
            finally:
                if subscription.endpoint != endpoint:
                    subscription.endpoint = endpoint
                    _ = await subscription.save()
        snapshot = await private_snapshot(
            event, realtime_client_http, token=token,
            denied_tokens=(auth_token_system_user2,), user_id=customer,
        )
        payload = require_json_object(snapshot.payload)
        assert payload["message"] == body and secret not in snapshot.model_dump_json()
        destination = f"/sync/c/{channel['channel_id']}"
        assert payload["action_url"] == f"{destination}?message={answer}"
        assert snapshot.event_id == event.event_id
        await verify_reply(answer)
        assert device.foreground_pid and device.foreground_pid != pid
        ready = (
            f"location.pathname === {json.dumps(destination)} && "
            "!!find(document,'sync-thread-drawer') && "
            f"!!find(find(document,'sync-thread-drawer').shadowRoot, 'sync-message-bubble[data-id={json.dumps(answer)}]')"
        )
        view = await open_view(device, device.foreground_pid, ready)
        try:
            assert await view.evaluate("window.__PLATFORM_BUS__.getState().auth.activeCompanyId") == PRIMARY
            assert await view.evaluate("window.__PLATFORM_BUS__.getState().auth.user.user_id") == customer
            assert not traffic.switches and not traffic.sends
            await device.screenshot(out / "support-reply.png")
        finally:
            await view.close()
