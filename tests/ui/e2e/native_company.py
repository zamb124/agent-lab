"""Company switch in the installed apps, with one real member and two scoped sessions."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import override

import pytest
import pytest_asyncio
from aiohttp import ClientSession, web

from apps.frontend.di import FrontendDi
from core.authz.company_sync import remove_company_member
from core.config import get_settings
from core.models.identity_models import Company, User
from core.push.channels import build_push_channels
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.tokens import get_token_service
from core.websocket.publisher import Notification, NotificationType
from tests.fixtures.auth import set_test_company_member_roles
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE
from tests.ui.desktop.native_chat import FIND
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.flows_e2e_helpers import (
    flows_company_origin,
    flows_doc_flow_id,
    write_policy_document,
)
from tests.ui.e2e.ios_webview import IOSDevice, simctl
from tests.ui.e2e.native_device import Device, PageView
from tests.ui.e2e.native_resume import (
    ORIGIN,
    SECOND_ORIGIN,
    SHELL_ORIGIN,
    Traffic,
    attach_document,
    compose,
    gateway,
    native_device,
    native_flow,
    open_session,
    open_view,
    pending,
    send,
    state,
    verify_document,
    verify_download,
    wait_for,
    wait_for_frame,
)
from tests.ui.e2e_worker import ui_e2e_company2_id, ui_e2e_company_id, ui_e2e_scope_headers
from tests.ui.harness import AppUI

PRIMARY = ui_e2e_company_id()
SECONDARY = ui_e2e_company2_id()
CHAT = "platform:core:flow_ui.mobile_chat"
DRAFTS = "platform:core:flow_ui.mobile_drafts"
READY = "!!find(document,'textarea[data-canon=composer]') && !!find(document,'platform-flow-ui')?.contextId"


@pytest_asyncio.fixture
async def member_token(frontend_di: FrontendDi, unique_id: str) -> AsyncIterator[str]:
    uid = f"member_{unique_id}"
    roles = ["owner", "admin"]
    companies = {PRIMARY: roles, SECONDARY: roles}
    user = User(user_id=uid, name="Mobile QA", emails=[f"{uid}@example.test"], companies=companies, active_company_id=PRIMARY)
    _ = await User.set(user)
    try:
        for company_id in companies:
            await set_test_company_member_roles(frontend_di.authz_service, company_id=company_id, user_id=uid, roles=roles)
        yield get_token_service().create_token(uid, company_id=PRIMARY, roles=roles)
    finally:
        for company_id in companies:
            _ = await Company.discard_member(company_id, uid)
            await remove_company_member(frontend_di.authz_service, company_id=company_id, user_id=uid)
        for subscription in await PushSubscription.list_by_last_used_at_desc(uid):
            _ = await subscription.delete_if_unchanged()
        assert await User.delete_by_id(uid)


@dataclass
class CompanyTraffic(Traffic):
    switches: list[str] = field(default_factory=list)
    private_values: tuple[str, ...] = ()
    leaks: list[str] = field(default_factory=list)
    second_token: str = field(default="", repr=False)
    sends: int = 0
    sessions: list[str] = field(default_factory=list)
    start: float = 0
    checkpoints: dict[str, int] = field(default_factory=dict)

    def begin_launch(self) -> None:
        self.checkpoints.clear()
        self.start = time.monotonic()

    def mark(self, name: str) -> None:
        if self.start:
            _ = self.checkpoints.setdefault(name, round((time.monotonic() - self.start) * 1000))

    @override
    def observe(self, request: web.Request, flow_id: str, body: bytes) -> None:
        super().observe(request, flow_id, body)
        if request.path in ("/login", "/dashboard", "/flows/") or request.path.endswith(("/auth/me", "/companies/me")):
            self.mark(request.path)
        if request.path.startswith(f"/flows/{flow_id}/session/"):
            self.mark("destination")
            self.sessions.append(request.path)
        if request.path.endswith("/auth/switch-company"):
            self.mark("switch")
            self.switches.append(str(parse_json_object(body)["company_id"]))
        if request.path.startswith("/flows/api/v1/") and request.method == "POST" and request.content_type == "application/json" and body:
            if parse_json_object(body).get("method") in ("SendMessage", "SendStreamingMessage"):
                self.sends += 1
        if "https://" + request.host == SECOND_ORIGIN:
            for value in self.private_values:
                if value in request.path_qs or value.encode() in body or value in request.headers.get("Referer", ""):
                    self.leaks.append(request.path)
            if request.path == "/flows/api/auth/me":
                self.second_token = request.cookies[AUTH_TOKEN_COOKIE]


async def switch(device: Device, pid: str, view: PageView, target: str) -> PageView:
    for selector in ("platform-button.tools", "platform-button.profile", ".company-picker-toggle"):
        query = "find(document," + json.dumps(selector) + ")"
        await wait_for(view, f"!!{query}?.getBoundingClientRect().height")
        assert await view.evaluate("(()=>{" + FIND + f"const button={query}; button.click(); return true;" + "})()")
    await wait_for(view, "!!find(document,'.company-picker-item:not(.active):not(.company-picker-item--create)')")
    assert await view.evaluate("(()=>{" + FIND + """
        const list = find(document,'.company-picker-list');
        const options = list.querySelectorAll('button:not(.active):not(.company-picker-item--create)');
        if (options.length !== 1 || !options[0].getBoundingClientRect().height) return false;
        options[0].click();
        return true;
    })()""")
    # A company switch navigates the same WebView. Keep its inspector attached
    # until the new document is ready or the engine explicitly replaces the target.
    return await open_view(device, pid, READY, view, origin=target)


async def chat(view: PageView) -> JsonObject:
    saved = (await state(view)).get(CHAT)
    assert isinstance(saved, str)
    record = parse_json_object(saved)
    assert await view.evaluate("(()=>{" + FIND + """
        const chat = find(document,'platform-flow-ui');
        return [chat.companyId, chat.contextId];
    })()""") == [record["companyId"], record["contextId"]]
    return record


async def check_access(traffic: CompanyTraffic, origin: str, first: JsonObject, file_id: str, owner: ClientSession) -> None:
    flow_id = str(first["flowId"])
    path = "/flows/api/v1/" + flow_id
    history = {"jsonrpc": "2.0", "method": "ListTasks", "id": "isolation",
               "params": {"contextId": first["contextId"], "includeArtifacts": True}}
    async with owner.post(path, json=history, allow_redirects=False) as response:
        assert response.status == 200
        result = require_json_object(parse_json_object(await response.read())["result"])
        (item,) = require_json_array(result["tasks"])
        task = require_json_object(item)
        assert task["contextId"] == first["contextId"]
        messages = [require_json_object(message) for message in require_json_array(task["history"])]
        (sent,) = [message for message in messages if message["role"] == "ROLE_USER"]
        (command,) = [r for r in traffic.commands if r["method"] == "SendStreamingMessage"]
        message = require_json_object(require_json_object(command["params"])["message"])
        assert sent["messageId"] == message["messageId"] and task["id"] == message["taskId"]
        assert file_id in json.dumps(sent)
    assert traffic.second_token
    async with ClientSession(cookies={AUTH_TOKEN_COOKIE: traffic.second_token}, headers=ui_e2e_scope_headers()) as client:
        async with client.get(origin + "/flows/api/auth/me", allow_redirects=False) as response:
            assert response.status == 200
            user = parse_json_object(await response.read())
            assert (user["user_id"], user["company_id"]) == (first["userId"], SECONDARY)
        for resource in ("download/" + file_id, file_id, file_id + "/preview"):
            async with client.get(origin + "/flows/api/v1/files/" + resource, allow_redirects=False) as response:
                assert response.status == 403, (resource, response.status)
        async with client.post(origin + path, json=history, allow_redirects=False) as response:
            if response.status == 200:
                error = parse_json_object(await response.read())
                assert "result" not in error
                assert error["error"] == {"code": -32000, "message": "Flow not found: " + flow_id}
            else:
                assert response.status in (403, 404), response.status


async def enable_notifications(device: IOSDevice, view: PageView) -> None:
    pwa = "window.__PLATFORM_BUS__.getState().pwa"
    if await view.evaluate(pwa + ".pushPermission") != "granted":
        assert await view.evaluate("""(()=>{
            window.__PLATFORM_BUS__.dispatch('pwa/push/permission_request_requested', null);
            return true;
        })()""")
        await device.tap("Allow", "Разрешить")
    await wait_for(view, pwa + ".pushPermission==='granted'")


async def open_banner(
    device: IOSDevice, first: JsonObject, out: Path, subscription: PushSubscription, traffic: CompanyTraffic,
) -> None:
    title = "Диалог готов"
    notification = Notification(
        title=title, message="Открыть диалог", type=NotificationType.TASK_COMPLETED, service="flows",
        action_url=f"/flows/{first['flowId']}/session/{first['contextId']}",
    )
    message = PushMessage.from_notification(
        str(first["contextId"]), notification, company_id=PRIMARY, recipient_id=str(first["userId"]),
    )
    payload = out.with_suffix(".apns")
    _ = payload.write_text(json.dumps(message.apns_payload()))
    async with device.banner(out.with_name(out.stem + "-banner.png"), traffic.begin_launch):
        if os.environ["LINNEX_SIM_PUSH"] == "apns":
            settings = get_settings()
            assert settings.push.apns_use_sandbox
            channels = build_push_channels(settings)
            try:
                channel = channels.channel_for(subscription)
                assert channel is not None and channel is channels.providers["default"].apns_push
                assert await channel.send(subscription, message) == PushOutcome.ACCEPTED
            finally:
                await channels.aclose()
        else:
            assert os.environ["LINNEX_SIM_PUSH"] == "simctl"
            _ = await simctl("push", device.device, device.bundle, str(payload))


async def notification_switch(device: IOSDevice, traffic: CompanyTraffic, flow_id: str, token: str, out: Path) -> None:
    pid, view = await open_session(device, flow_id, token, entry=SHELL_ORIGIN)
    try:
        first = await chat(view)
        assert first["companyId"] == PRIMARY and first["flowId"] == flow_id
        traffic.private_values = (flow_id, str(first["contextId"]))
        view = await switch(device, pid, view, SECOND_ORIGIN)
        assert (await chat(view))["companyId"] == SECONDARY
        await enable_notifications(device, view)
        async with asyncio.timeout(30):
            while not (subscriptions := await PushSubscription.list_by_last_used_at_desc(str(first["userId"]))):
                await asyncio.sleep(.25)
        subscription, = subscriptions
        assert subscription.platform == "ios_native" and subscription.keys.get("app_id") == device.bundle
        assert subscription.endpoint.startswith("apns:")
        cold = os.environ.get("LINNEX_SIM_COLD") == "1"
        traffic.sessions.clear()
        if cold:
            await view.close()
            await device.terminate()
        await open_banner(device, first, out, subscription, traffic)
        assert (pid != device.foreground_pid) == cold
        traffic.mark("foreground")
        view = await open_view(device, device.foreground_pid, READY, None if cold else view, origin=ORIGIN)
        traffic.mark("interactive")
        assert await chat(view) == first
        assert traffic.sessions == [f"/flows/{flow_id}/session/{first['contextId']}"]
        assert traffic.switches == [SECONDARY, PRIMARY]
        assert not traffic.leaks and not traffic.sends
        await wait_for(view, "window.__PLATFORM_BUS__.getState().pwa.pushRegistered")
        refreshed, = await PushSubscription.list_by_last_used_at_desc(str(first["userId"]))
        assert refreshed.push_subscription_id == subscription.push_subscription_id
        await device.screenshot(out.with_name(out.stem + "-notification.png"))
    finally:
        _ = out.with_suffix(".json").write_text(json.dumps(traffic.checkpoints))
        await view.close()
        await device.terminate()


async def exercise(
    device: Device, traffic: CompanyTraffic, origin: str, flow_id: str, token: str, document: Path, out: Path, owner: ClientSession,
) -> str:
    pid, view = await open_session(device, flow_id, token, entry=SHELL_ORIGIN)
    try:
        await device.stage(document)
        await compose(view, "срок ВОЗВРАТА")
        await attach_document(device, view, document)
        await send(view)
        file_id = await verify_document(view, traffic.uploaded)
        assert await pending(view) == []
        await device.screenshot(out)
        first = await chat(view)
        assert first["companyId"] == PRIMARY and first["flowId"] == flow_id
        draft = "A-" + flow_id
        await compose(view, draft)
        await attach_document(device, view, document)
        traffic.private_values = (flow_id, file_id, str(first["contextId"]), document.name)
        view = await switch(device, pid, view, SECOND_ORIGIN)
        assert not traffic.leaks
        second = await chat(view)
        assert second["companyId"] == SECONDARY and second["userId"] == first["userId"]
        assert second["contextId"] != first["contextId"]
        assert DRAFTS not in await state(view)
        assert await pending(view) == []
        await check_access(traffic, origin, first, file_id, owner)
        second_text = "B-" + str(second["contextId"])
        await compose(view, second_text)
        await wait_for_frame(view)
        assert second_text in str((await state(view))[DRAFTS])
        await view.close()
        await device.terminate()
        traffic.begin_launch()
        pid = await device.launch()
        traffic.mark("launch_return")
        if isinstance(device, AndroidDevice):
            traffic.checkpoints["native_first_route_ms"] = device.first_route_ms
        view = await open_view(device, pid, READY, origin=SECOND_ORIGIN)
        traffic.mark("interactive")
        _ = out.with_suffix(".json").write_text(json.dumps(traffic.checkpoints))
        assert await chat(view) == second
        assert await view.evaluate("(()=>{" + FIND + """
            return !find(document,'#missing-files,.composer-file-chip,.cards a.fu-file')
                && find(document,'textarea[data-canon=composer]').value === """ + json.dumps(second_text) + """
        })()""")
        assert flow_id not in json.dumps(await state(view))
        await device.screenshot(out.with_name(out.stem + "-second.png"))
        view = await switch(device, pid, view, ORIGIN)
        await wait_for(view, "!!find(document,'#missing-files') && !!find(document,'.cards a.fu-file')")
        assert await chat(view) == first
        assert await view.evaluate("(()=>{" + FIND + """
            const root = find(document,'flow-ui-conversation').shadowRoot;
            return root.querySelector('textarea[data-canon=composer]').value === """ + json.dumps(draft) + """
                && root.querySelectorAll('.cards a.fu-file').length === 1
                && root.querySelector('.cards a.fu-file').getAttribute('data-file-id') === """ + json.dumps(file_id) + """
                && !root.querySelector('.composer .composer-file-chip') && root.querySelector('.send').disabled;
        })()""")
        assert second_text not in json.dumps(await state(view))
        assert await pending(view) == []
        await wait_for_frame(view)
        await device.screenshot(out.with_name(out.stem + "-return.png"))
        assert traffic.switches == [SECONDARY, PRIMARY]
        assert not traffic.leaks
        assert traffic.sends == 1 and traffic.attempted == traffic.uploaded and len(traffic.uploaded) == 3
        return file_id
    finally:
        await view.close()
        await device.terminate()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.timeout(360)
@pytest.mark.parametrize("product", ["linnex", "agents"])
async def test_company(
    flows_ui: AppUI, frontend_ui: AppUI, unique_id: str, member_token: str,
    product: str, tmp_path: Path,
) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    device = native_device(directory, product, SECOND_ORIGIN, SHELL_ORIGIN)
    document = tmp_path / f"Policy-{unique_id}.docx"
    push = os.environ.get("LINNEX_SIM_PUSH")
    if not push:
        write_policy_document(document, 29)
    flow_id = flows_doc_flow_id("native", unique_id)
    traffic = CompanyTraffic()
    out = tmp_path / f"{product}.png"
    async with gateway(directory, frontend_ui, flows_ui, flow_id, traffic):
        async with native_flow(device, flows_ui.origin, flow_id, member_token, document) as client:
            if push:
                assert isinstance(device, IOSDevice) and push in ("simctl", "apns")
                await notification_switch(device, traffic, flow_id, member_token, out)
            else:
                file_id = await exercise(device, traffic, flows_company_origin(flows_ui.origin), flow_id, member_token, document, out, client)
                await verify_download(client, file_id, document)
    if isinstance(device, AndroidDevice):
        await device.verify_stops()
