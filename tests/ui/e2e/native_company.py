"""Company switch in the installed apps, with one real member and two scoped sessions."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import median
from typing import override
from uuid import uuid4

import pytest
import pytest_asyncio
from aiohttp import ClientSession, web
from httpx2 import AsyncClient

from apps.flows.src.tasks.scheduled_tasks import (
    notify_scheduled_completion,
    scheduled_completion_notification,
)
from apps.frontend.di import FrontendDi
from core.ai.providers import LINNEX_LLM_AUTO_MODEL, LINNEX_LLM_PROVIDER
from core.authz.company_sync import remove_company_member
from core.calendar.reminders import meeting_reminder
from core.config import get_settings
from core.identity.company_membership import remove_company_membership
from core.models.identity_models import Company, User
from core.push.channels import get_push_channels
from core.push.delivery import PushReport, deliver_push, delivery_receipt_key
from core.push.message import PushMessage
from core.push.models import PushSubscription
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.tokens import get_token_service
from tests.fixtures.auth import set_test_company_member_roles
from tests.realtime.centrifugo_ws import connect_centrifugo
from tests.realtime.flow_notifications import completion_job, completion_snapshot
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE
from tests.ui.desktop.native_chat import FIND
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.flows_e2e_helpers import (
    flows_company_origin,
    flows_doc_flow_id,
    write_policy_document,
)
from tests.ui.e2e.ios_webview import IOSDevice, simctl
from tests.ui.e2e.native_catalog import Catalog, catalog_entry, fingerprint
from tests.ui.e2e.native_delivery import (
    registration_token,
    send_native_test,
    timer_meeting,
    verify_remote_timer,
)
from tests.ui.e2e.native_device import Device, PageView
from tests.ui.e2e.native_resume import (
    ICONS_READY,
    LOGIN_READY,
    ORIGIN,
    SECOND_ORIGIN,
    SHELL_ORIGIN,
    Traffic,
    attach_document,
    compose,
    gateway,
    native_device,
    native_flow,
    native_frontend_port,
    open_session,
    open_view,
    pending,
    send,
    sign_in,
    state,
    verify_document,
    verify_download,
    verify_turn,
    wait_for,
    wait_for_frame,
)
from tests.ui.e2e_worker import ui_e2e_company2_id, ui_e2e_company_id, ui_e2e_scope_headers
from tests.ui.harness import AppUI

PRIMARY = ui_e2e_company_id()
SECONDARY = ui_e2e_company2_id()
LAUNCHES = int(os.environ.get("LINNEX_SIM_LAUNCHES", "1"))
DELAYED_LAUNCH = os.environ.get("LINNEX_SIM_SLOW") == "1"
if LAUNCHES < 1:
    raise ValueError("LINNEX_SIM_LAUNCHES must be positive")
CHAT = "platform:core:flow_ui.mobile_chat"
DRAFTS = "platform:core:flow_ui.mobile_drafts"
DRAFT = "Уточнить дату встречи"
READY = "!!find(document,'textarea[data-canon=composer]') && !!find(document,'platform-flow-ui')?.contextId"


@asynccontextmanager
async def member(frontend_di: FrontendDi, unique_id: str, active: str) -> AsyncGenerator[str]:
    uid = f"member_{unique_id}"
    roles = ["owner", "admin"]
    companies = {PRIMARY: roles, SECONDARY: roles}
    user = User(user_id=uid, name="Mobile QA", emails=[f"{uid}@example.test"], companies=companies, active_company_id=active)
    _ = await User.set(user)
    try:
        for company_id in companies:
            await set_test_company_member_roles(frontend_di.authz_service, company_id=company_id, user_id=uid, roles=roles)
        yield get_token_service().create_token(uid, company_id=active, roles=roles)
    finally:
        remaining = await User.get(uid)
        assert remaining is not None
        for company_id in remaining.companies:
            _ = await Company.discard_member(company_id, uid)
            await remove_company_member(frontend_di.authz_service, company_id=company_id, user_id=uid)
        for subscription in await PushSubscription.list_by_last_used_at_desc(uid):
            _ = await subscription.delete_if_unchanged()
        assert await User.delete_by_id(uid)


@pytest_asyncio.fixture
async def member_token(frontend_di: FrontendDi, unique_id: str) -> AsyncIterator[str]:
    async with member(frontend_di, unique_id, PRIMARY) as token:
        yield token


@dataclass(kw_only=True)
class CompanyTraffic(Traffic):
    product: str
    logouts: list[str | None] = field(default_factory=list)
    switches: list[str] = field(default_factory=list)
    private_values: tuple[str, ...] = ()
    leaks: list[str] = field(default_factory=list)
    second_token: str = field(default="", repr=False)
    sends: int = 0
    sessions: list[str] = field(default_factory=list)
    catalog: Catalog | None = None
    catalog_digest: str = ""
    background: list[dict[str, int]] = field(default_factory=list)
    cold_runs: list[dict[str, int]] = field(default_factory=list)
    delayed_run: dict[str, int] = field(default_factory=dict)
    stage: str = "setup"
    launch_reads: int = 0
    last_switch: dict[str, str | int] = field(default_factory=dict)
    destination: asyncio.Event = field(default_factory=asyncio.Event)
    start: float = 0
    checkpoints: dict[str, int] = field(default_factory=dict)
    requests: list[dict[str, str | int]] = field(default_factory=list)

    def begin_launch(self) -> None:
        self.launch_reads = 0
        self.destination.clear()
        self.checkpoints.clear()
        self.requests.clear()
        self.start = time.monotonic()

    def mark(self, name: str) -> None:
        if self.start:
            _ = self.checkpoints.setdefault(name, round((time.monotonic() - self.start) * 1000))

    def foreground(self) -> None:
        self.mark("foreground")

    async def open_destination(
        self, device: Device, pid: str, origin: str, view: PageView | None = None,
    ) -> PageView:
        # The inspector for the launcher can disappear during a domain switch.
        async with asyncio.timeout(75):
            _ = await self.destination.wait()
            self.mark("inspector_start")
            page = await open_view(device, pid, READY, view, origin=origin)
            await self.record_ready(page)
            return page

    async def record_ready(self, view: PageView) -> None:
        self.mark("interactive")
        await wait_for(view, "['linnex.route','linnex.composer'].every(name => performance.getEntriesByName(name,'mark').length)")
        # Bracket one clock sample. This includes native startup without charging
        # the composer for time spent waiting for the inspector to attach.
        before = time.monotonic()
        frame, composer, sample, *navigation = require_json_array(await view.evaluate("""(() => {
            const marks = performance.getEntriesByName('linnex.composer', 'mark');
            const route = performance.getEntriesByName('linnex.route', 'mark')[0];
            const [nav] = performance.getEntriesByType('navigation');
            if (marks.length !== 1 || marks[0].detail !== null || !route || !nav) return [];
            return [route.startTime, marks[0].startTime, performance.now(), nav.fetchStart,
                nav.domainLookupStart, nav.domainLookupEnd, nav.connectStart, nav.connectEnd,
                nav.requestStart, nav.responseStart, nav.responseEnd, nav.domInteractive,
                nav.domContentLoadedEventStart, nav.domContentLoadedEventEnd].map(Math.round);
        })()"""))
        after = time.monotonic()
        assert isinstance(frame, int) and isinstance(composer, int) and isinstance(sample, int)
        phases = ("fetch", "dns_start", "dns_end", "connect_start", "connect_end", "request",
                  "response", "response_end", "dom", "dom_content_start", "dom_content_end")
        previous = 0
        for phase, value in zip(phases, navigation, strict=True):
            assert isinstance(value, int) and previous <= value <= sample, (phase, navigation, sample)
            self.checkpoints[f"document_{phase}_ms"] = value
            previous = value
        assert 0 <= frame <= sample and 0 <= composer <= sample
        self.checkpoints.update(
            document_frame_ms=frame, document_composer_ms=composer, document_sample_ms=sample,
            composer_lower_ms=round((before - self.start) * 1000) - sample + composer - 2,
            composer_upper_ms=round((after - self.start) * 1000) - sample + composer + 2,
        )
        # Resource Timing uses the document's clock. Keep inspection outside
        # the clock bracket and never export resource URLs or query strings.
        resources = require_json_array(await view.evaluate("""(() => {
            const entries = performance.getEntriesByType('resource');
            return ['/static/core/lib/assets/brand-sync-bootstrap.js', '/flows/static/index.js', '/flows/api/auth/me']
                .map(path => entries.filter(entry => new URL(entry.name).pathname === path)
                    .map(entry => [Math.round(entry.startTime), Math.round(entry.responseEnd)]));
        })()"""))
        for label, entries in zip(("bootstrap", "entry", "auth"), resources, strict=True):
            entry, = require_json_array(entries)
            start, end = require_json_array(entry)
            assert isinstance(start, int) and isinstance(end, int) and 0 <= start <= end <= sample, (label, entry)
            self.checkpoints[f"document_{label}_start_ms"] = start
            self.checkpoints[f"document_{label}_end_ms"] = end

    def verify_icon_launch(self) -> None:
        assert self.launch_reads == 1
        assert "/frontend/api/companies/me" not in self.checkpoints
        # Only Linnex resolves the saved conversation on the company dashboard.
        # Both /me calls have the same path but belong to different documents.
        auth = "/frontend/api/auth/me"
        hops = [("/login", "/login"), (auth, "launch_auth")]
        if self.product == "linnex":
            hops.extend([("/dashboard", "/dashboard"), (auth, "dashboard_auth")])
        hops.extend([("/flows/", "/flows/"), ("/flows/api/auth/me", "/flows/api/auth/me")])
        tracked = {path for path, _ in hops} | {"/dashboard"}
        navigation = [item for item in self.requests if item["route"] in tracked]
        assert [item["route"] for item in navigation] == [path for path, _ in hops]
        assert self.checkpoints["/flows/api/auth/me"] <= self.checkpoints["inspector_start"] <= self.checkpoints["interactive"]
        for (_, label), item in zip(hops, navigation, strict=True):
            self.record_response(label, item)
        # Chat requests can run concurrently. Each must complete exactly once.
        for label in ("interface", "ListTasks", "registry"):
            matches = [item for item in self.requests if item["route"] == label]
            assert len(matches) == 1, (label, matches)
            self.record_response(label, matches[0])
        # All three offsets use the gateway clock. The browser can serialize
        # transfers, so record observed overlap instead of assuming it.
        starts = self.checkpoints
        pair = ("ListTasks", "registry")
        interface_end = starts["interface"] + starts["interface_body_ms"]
        assert all(starts[name] >= interface_end - 2 for name in pair)
        end = min(starts[name] + starts[name + "_body_ms"] for name in pair)
        self.checkpoints["history_catalog_overlap_ms"] = max(0, end - max(starts[name] for name in pair))
        for resource in ("brand", "translations"):
            matches = [item for item in self.requests if item["route"] == resource]
            self.checkpoints[f"{resource}_requests"] = len(matches)
            for index, item in enumerate(matches):
                self.record_response(f"{resource}_{index + 1}", item)

    def record_response(self, label: str, item: dict[str, str | int]) -> None:
        start, duration = item["start_ms"], item.get("body_ms")
        assert item["status"] == 200 and isinstance(start, int) and isinstance(duration, int), item
        self.checkpoints[label] = start
        self.checkpoints[label + "_body_ms"] = duration

    def save_launch(self, out: Path) -> None:
        report: dict[str, object] = {**self.checkpoints, "requests": self.requests, "scenario_disconnects": self.disconnects}
        if self.catalog_digest:
            report["catalog_sha256"] = self.catalog_digest
        if self.background:
            report["background"] = self.background
        if self.cold_runs:
            report["cold_runs"] = self.cold_runs
            # The first launch may still be warming WebView caches. Keep both clock bounds.
            repeats = self.cold_runs[1:]
            if repeats:
                lower = median(run["composer_lower_ms"] for run in repeats)
                upper = median(run["composer_upper_ms"] for run in repeats)
                report["repeat_composer"] = {
                    "samples": len(repeats), "median_lower_ms": lower, "median_upper_ms": upper,
                    "target_ms": 1000, "target": "met" if upper <= 1000 else "missed" if lower > 1000 else "uncertain",
                }
        if self.delayed_run:
            report["delayed_run"] = self.delayed_run
        _ = out.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")

    @override
    def observe(self, request: web.Request, flow_id: str, body: bytes) -> dict[str, str | int] | None:
        _ = super().observe(request, flow_id, body)
        # Only stable labels. Never persist queries, hosts or session identifiers.
        route = ""
        if request.path == "/frontend/api/auth/me" and request.query.get("view") == "launch":
            self.launch_reads += 1
        if request.path in (
            "/login", "/dashboard", "/flows/", "/frontend/api/auth/me", "/flows/api/auth/me",
            "/frontend/api/companies/me", "/flows/api/companies/me", "/static/frontend/index.js", "/flows/static/index.js",
        ):
            route = request.path
            if route == "/flows/":
                # A previous document cannot signal readiness for this one.
                self.realtime_ready: asyncio.Event = asyncio.Event()
            elif route == "/flows/api/auth/me" and "/flows/" in self.checkpoints:
                # The navigation request can still belong to the outgoing page.
                # Attach only once the new Flows document runs its own bootstrap.
                self.destination.set()
        elif request.path.startswith(f"/flows/{flow_id}/session/"):
            route = "destination"
            self.sessions.append(request.path)
            self.destination.set()
        elif request.path.endswith("/auth/logout"):
            self.logouts.append(request.headers.get("X-Push-Subscription-Id"))
        elif request.path.endswith("/auth/switch-company"):
            route = "switch"
            self.switches.append(str(parse_json_object(body)["company_id"]))
        elif request.path.endswith("/api/push/subscribe") and request.method == "POST":
            keys = require_json_object(parse_json_object(body)["keys"])
            # Only the lifecycle phase is recorded. Tokens never go into the evidence.
            route = "activity_registration" if "activity_token" in keys else "device_registration"
        elif request.path.endswith("/interface"):
            route = "interface"
        elif request.path.startswith("/flows/api/v1/registry/"):
            route = "registry"
        elif request.path.startswith("/flows/api/v1/sessions/"):
            route = "sessions"
        elif request.path.startswith("/flows/api/v1/files/"):
            route = "files"
        elif request.path.startswith("/realtime/api/v1/events/") and request.path.endswith("/terminal"):
            route = "terminal"
        elif request.path.startswith("/flows/api/"):
            route = "flows_api"
        elif request.path == "/frontend/api/platform/brand":
            route = "brand"
        elif request.path.startswith("/api/i18n/"):
            route = "translations"
        elif request.path == "/manifest.json":
            route = "manifest"
        elif request.path.startswith("/frontend/api/"):
            route = "frontend_api"
        elif request.path.startswith(("/static/", "/flows/static/")):
            route = "asset"
        if request.path.startswith("/flows/api/v1/") and request.method == "POST" and request.content_type == "application/json" and body:
            method = parse_json_object(body).get("method")
            if method in ("SendMessage", "SendStreamingMessage"):
                self.sends += 1
            if method in ("SendMessage", "SendStreamingMessage", "ListTasks", "GetTask", "SubscribeToTask"):
                route = str(method)
        if "https://" + request.host == SECOND_ORIGIN:
            for value in self.private_values:
                if value in request.path_qs or value.encode() in body or value in request.headers.get("Referer", ""):
                    self.leaks.append(request.path)
            if request.path == "/flows/api/auth/me":
                self.second_token = request.cookies[AUTH_TOKEN_COOKIE]
        if not route:
            return None
        sample: dict[str, str | int] = {"route": route, "stage": self.stage}
        if route == "asset":
            kind = "other"
            for segment, group in (
                ("/chunks/", "module"), ("/_chunks/", "module"), ("/icons/", "icon"), ("/service_logos/", "logo"),
                ("/brand-sync-bootstrap.js", "bootstrap"), (".woff", "font"), (".css", "stylesheet"),
            ):
                if segment in request.path:
                    kind = group
                    break
            sample["asset"] = kind
            return sample
        if route == "switch":
            self.last_switch = sample
        if not self.start:
            return sample
        self.mark(route)
        sample["start_ms"] = round((time.monotonic() - self.start) * 1000)
        self.requests.append(sample)
        return sample


async def profile_action(view: PageView, action: str) -> None:
    for selector in ("platform-button.tools", "platform-button.profile", action):
        query = "find(document," + json.dumps(selector) + ")"
        await wait_for(view, f"!!{query}?.getBoundingClientRect().height")
        assert await view.evaluate("(()=>{" + FIND + f"const button={query}; button.click(); return true;" + "})()")


async def switch(device: Device, pid: str, view: PageView, target: str) -> PageView:
    await profile_action(view, ".company-picker-toggle")
    # Verify the actual sheet before navigating away. A button's layout box can
    # exist while its icon and the service logos are still blank.
    await wait_for(view, "(() => {" + ICONS_READY + """
        const list = find(document, '.company-picker-list');
        if (!list?.querySelector('.company-picker-item:not(.active):not(.company-picker-item--create)')) return false;
        const sheet = list.getRootNode();
        const logos = sheet.querySelector('platform-services-launcher')?.shadowRoot?.querySelectorAll('.icon-wrap img');
        return logos?.length > 0 && [...logos].every(img => img.complete && img.naturalWidth > 0) && iconsReady(sheet);
    })()""")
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


@asynccontextmanager
async def launch_load(frontend: AppUI, traffic: CompanyTraffic) -> AsyncGenerator[None]:
    """One brand and one translation request per second, outside the WebView's gateway."""
    if os.environ.get("LINNEX_SIM_LOAD") != "1":
        yield
        return
    stopped = asyncio.Event()
    origin = f"http://127.0.0.1:{native_frontend_port(frontend)}"

    async def measure(client: ClientSession, path: str) -> int:
        start = time.monotonic()
        async with client.get(path, allow_redirects=False) as response:
            assert response.status == 200 and response.content_type == "application/json"
            assert await response.read()
        return round(1000 * (time.monotonic() - start))

    async def sample() -> None:
        async with ClientSession(origin, headers={"Host": "lvh.me"}) as client:
            deadline = time.monotonic()
            while not stopped.is_set():
                lag = round(1000 * (time.monotonic() - deadline))
                async with asyncio.TaskGroup() as pair:
                    brand = pair.create_task(measure(client, "/frontend/api/platform/brand"))
                    locale = pair.create_task(measure(client, "/api/i18n/ru"))
                traffic.background.append({"lag_ms": lag, "brand_ms": brand.result(), "translations_ms": locale.result()})
                deadline += 1
                # Do not send a burst of catch-up requests on an overloaded host.
                if deadline <= time.monotonic():
                    deadline = time.monotonic()
                try:
                    _ = await asyncio.wait_for(stopped.wait(), deadline - time.monotonic())
                except TimeoutError:
                    continue

    async with asyncio.TaskGroup() as group:
        _ = group.create_task(sample())
        try:
            yield
        finally:
            stopped.set()


async def model_choices(client: ClientSession, origin: str) -> list[list[str]]:
    """Independent reference from the editor APIs, outside the measured WebView launch."""
    async def values(kind: str, **params: str) -> list[str]:
        url = f"{origin}/flows/api/v1/registry/{kind}/values"
        async with client.get(url, params={"capability": "llm_chat", **params}, allow_redirects=False) as response:
            assert response.status == 200
            items = require_json_array(parse_json_object(await response.read())["items"])
            result: list[str] = []
            for item in items:
                value = item if isinstance(item, str) else require_json_object(item)["value"]
                assert isinstance(value, str) and value
                result.append(value)
            return result

    choices: list[list[str]] = []
    providers = await values("providers")
    assert providers
    for provider in providers:
        for model in await values("models", provider=provider):
            if (provider, model) != (LINNEX_LLM_PROVIDER, LINNEX_LLM_AUTO_MODEL):
                choices.append([provider, model])
    return choices


async def select_first_model(device: Device, view: PageView, choices: list[list[str]], out: Path) -> None:
    if not choices:
        assert not os.environ.get("LINNEX_SIM_MODEL_PROVIDER")
        return
    picker = "find(document,'flow-ui-model-picker')?.shadowRoot"
    await wait_for(view, f"!!{picker}?.querySelector('button.trigger:enabled')")
    if isinstance(device, IOSDevice):
        label = await view.evaluate("(()=>{" + FIND + f"return {picker}.querySelector('button.trigger').getAttribute('aria-label')" + "})()")
        assert isinstance(label, str) and label
        await device.tap(label)
    else:
        assert await view.evaluate("(()=>{" + FIND + f"{picker}.querySelector('button.trigger').click();return true;" + "})()")
    await wait_for(view, f"{picker}?.querySelectorAll('button.option').length > 1")
    await wait_for(view, f"{picker}?.querySelector('.menu')?.getAnimations().length === 0")
    if isinstance(device, IOSDevice):
        assert await view.evaluate("(()=>{" + FIND + """
            const root = find(document,'flow-ui-model-picker').shadowRoot;
            const box = root.querySelector('.menu').getBoundingClientRect();
            const distinct = [...root.querySelectorAll('.option')].every(row =>
                row.querySelector('.label').textContent !== row.querySelector('.meta')?.textContent);
            return distinct && root.activeElement !== root.querySelector('input') && box.left >= 8 && box.top >= 8
                && box.right <= visualViewport.width - 8 && box.bottom <= visualViewport.height;
        })()""")
        await device.screenshot(out.with_name(out.stem + "-picker.png"))
    assert await view.evaluate("(()=>{" + FIND + f"{picker}.querySelectorAll('button.option')[1].click();return true;" + "})()")
    await wait_for(view, "!!find(document,'platform-flow-ui').llmSelection")
    assert await view.evaluate("(()=>{" + FIND + """
        const {provider, model} = find(document,'platform-flow-ui').llmSelection;
        return [provider, model];
    })()""") == choices[0]


async def check_access(traffic: CompanyTraffic, origin: str, first: JsonObject, file_id: str, owner: ClientSession) -> list[list[str]]:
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
        return await model_choices(client, origin)


async def enable_notifications(device: IOSDevice | AndroidDevice, view: PageView) -> None:
    pwa = "window.__PLATFORM_BUS__.getState().pwa"
    if await view.evaluate(pwa + ".pushPermission") != "granted":
        assert await view.evaluate("""(()=>{
            window.__PLATFORM_BUS__.dispatch('pwa/push/permission_request_requested', null);
            return true;
        })()""")
        if isinstance(device, AndroidDevice):
            await device.allow_notifications()
        else:
            await device.tap("Allow", "Разрешить")
    await wait_for(view, pwa + ".pushPermission==='granted'")


@dataclass(frozen=True)
class NotificationProbe:
    realtime: AsyncClient
    frontend: FrontendDi

    async def deliver_timer(self, product: str, message: PushMessage) -> None:
        user = message.recipient_id
        assert get_settings().push.apns_use_sandbox and user and user.startswith("member_")
        # Exercise the normal catalog and Redis deduplication on one temporary membership.
        target = replace(message, products=(product,))
        redis = self.frontend.redis_client
        assert await deliver_push(user, target, redis=redis) == PushReport(accepted=1)
        assert await deliver_push(user, target, redis=redis) == PushReport(skipped=1)


async def stop_for_push(device: IOSDevice | AndroidDevice) -> None:
    if isinstance(device, AndroidDevice):
        await device.stop_for_push()
    else:
        await device.terminate()


async def open_banner(
    device: IOSDevice | AndroidDevice, first: JsonObject, out: Path, subscription: PushSubscription, traffic: CompanyTraffic,
    probe: NotificationProbe,
) -> PushMessage | None:
    flow_id = str(first["flowId"])
    session_id = f"{flow_id}:{first['contextId']}"
    task_id = str(uuid4())
    response = "Открыть диалог"
    banner = out.with_name(out.stem + "-banner.png")
    notification = scheduled_completion_notification(
        flow_id=flow_id, session_id=session_id, task_id=task_id, response=response,
    )
    android = isinstance(device, AndroidDevice)
    banner_wait = (device.banner(banner, traffic.begin_launch, traffic.foreground, action=True)
                   if isinstance(device, AndroidDevice) else device.banner(banner, traffic.begin_launch, traffic.foreground))
    if os.environ["LINNEX_SIM_PUSH"] == "simctl" or (android and os.environ.get("PUSH_TEST_FCM_FILE")):
        message = PushMessage.from_notification(
            task_id, notification, company_id=PRIMARY, recipient_id=subscription.user_id,
        )
        async with banner_wait:
            if isinstance(device, AndroidDevice):
                await send_native_test(device, subscription, message)
                return message
            payload = out.with_suffix(".apns")
            _ = payload.write_text(json.dumps(message.apns_payload()))
            _ = await simctl("push", device.device, device.bundle, str(payload))
        return None

    assert os.environ["LINNEX_SIM_PUSH"] == ("fcm" if android else "apns")
    assert get_settings().push.apns_use_sandbox
    channels = get_push_channels()
    channel = channels.channel_for(subscription)
    provider = channels.providers["default"]
    assert channel is not None and channel is (provider.fcm_push if android else provider.apns_push)
    async with completion_job(
        company_id=PRIMARY, user_id=subscription.user_id, flow_id=flow_id, session_id=session_id, task_id=task_id,
    ) as token, connect_centrifugo(token) as socket:
        async with banner_wait:
            await notify_scheduled_completion(
                flow_id=flow_id, session_id=session_id, task_id=task_id,
                initiator_user_id=subscription.user_id, response=response,
            )
        event = await completion_snapshot(socket, probe.realtime, denied_token=traffic.second_token, task_id=task_id)
    key = delivery_receipt_key(event.event_id, subscription.push_subscription_id)
    async with asyncio.timeout(10):
        while await probe.frontend.redis_client.get(key) != "done":
            await asyncio.sleep(.1)
    return PushMessage.from_notification(
        event.event_id, notification, company_id=PRIMARY, recipient_id=subscription.user_id,
    )


async def check_delivered(view: PageView, event_id: str | None) -> None:
    mark = json.dumps(uuid4().hex)
    expected = "notifications.length === 0" if event_id is None else (
        "notifications.some(n => (n.data.event_id ?? n.tag) === " + json.dumps(event_id) + ")"
    )
    assert await view.evaluate("""(()=>{
        const finish = detail => performance.mark(""" + mark + """, {detail});
        void window.Capacitor.Plugins.PushNotifications.getDeliveredNotifications()
            .then(({notifications}) => finish(""" + expected + """), () => finish(false));
        return true;
    })()""")
    entries = "performance.getEntriesByName(" + mark + ")"
    await wait_for(view, entries + ".length === 1")
    assert await view.evaluate(entries + "[0].detail") is True


async def replay(
    device: IOSDevice | AndroidDevice, subscription: PushSubscription, message: PushMessage, out: Path, *, tap: bool, cold: bool = False,
    before_tap: Callable[[], Awaitable[None]] | None = None,
) -> None:
    # Re-deliver the same test event at the transport boundary, as if already in flight at logout.
    pid = device.foreground_pid
    async with device.banner(out, tap=tap, before_tap=before_tap):
        await send_native_test(device, subscription, message)
    assert (device.foreground_pid != pid) == cold


async def restart_from_banner(
    device: IOSDevice | AndroidDevice, view: PageView, traffic: CompanyTraffic, out: Path, subscription: PushSubscription, message: PushMessage,
    *, revoke: Callable[[], Awaitable[None]] | None = None,
) -> PageView:
    expected = await chat(view)
    rightful = expected["userId"] == message.recipient_id and revoke is None
    origin = ORIGIN if rightful else SECOND_ORIGIN
    launches = traffic.launch_reads
    switches = traffic.switches.copy()
    previous = traffic.sessions.copy()
    index = len(traffic.launches)
    await view.close()
    await stop_for_push(device)
    await replay(device, subscription, message, out.with_name(out.stem + "-banner.png"), tap=True, cold=True, before_tap=revoke)
    view = await open_view(device, device.foreground_pid, READY, origin=origin)
    try:
        assert await chat(view) == expected
        await wait_for(view, "window.__PLATFORM_BUS__.getState().pwa.pushRegistered")
        routes = traffic.launches[index:]
        assert routes.count("/login") == 1 and traffic.launch_reads == launches + 1
        assert "/frontend/api/companies/me" not in routes
        if rightful:
            assert "/dashboard" not in routes and "/flows/" not in routes
            assert traffic.sessions == [*previous, message.url]
        else:
            assert traffic.sessions == previous
            assert await view.evaluate("(()=>{" + FIND + "return find(document,'textarea[data-canon=composer]').value})()") == DRAFT
        if revoke:
            assert traffic.switches == [*switches, PRIMARY]
            status = traffic.last_switch["status"]
            assert isinstance(status, int) and status == 403
            traffic.checkpoints.update(revoked_switch_status=status, revoked_dialog_requests=len(traffic.sessions) - len(previous))
            assert await view.evaluate("location.pathname") != message.url
        else:
            assert traffic.switches == switches
        assert not traffic.leaks and not traffic.sends and await pending(view) == []
        await device.screenshot(out)
        return view
    except BaseException:
        await view.close()
        raise


async def revoked_banner(
    device: IOSDevice | AndroidDevice, view: PageView, traffic: CompanyTraffic, out: Path, subscription: PushSubscription,
    message: PushMessage, frontend_di: FrontendDi,
) -> PageView:
    view = await switch(device, device.foreground_pid, view, SECOND_ORIGIN)
    user = await User.get(subscription.user_id)
    company = await Company.get(PRIMARY)
    assert user and company and PRIMARY in user.companies and user.active_company_id == SECONDARY
    assert (await chat(view))["userId"] == user.user_id == message.recipient_id
    await compose(view, DRAFT)
    assert DRAFT in str((await state(view))[DRAFTS])

    async def revoke() -> None:
        # The OS has already presented this exact test notification.
        await remove_company_membership(authz=frontend_di.authz_service, company=company, user=user)

    view = await restart_from_banner(device, view, traffic, out, subscription, message, revoke=revoke)
    stored = await User.get(user.user_id)
    assert stored and stored.active_company_id == SECONDARY and PRIMARY not in stored.companies
    return view


async def check_ignored_tap(
    device: IOSDevice | AndroidDevice, view: PageView, traffic: CompanyTraffic, out: Path, subscription: PushSubscription, message: PushMessage,
) -> None:
    current = await chat(view)
    before = await view.evaluate("location.href")
    await compose(view, DRAFT)
    # Observe the real bridge, including the event id. A missed tap cannot pass this negative test.
    mark = json.dumps(uuid4().hex)
    assert await view.evaluate("(()=>{" + FIND + """
        const original = document;
        const composer = find(document,'textarea[data-canon=composer]');
        const observer = window.Capacitor.Plugins.PushNotifications.addListener(
            'pushNotificationActionPerformed', ({actionId,notification}) => {
                if (actionId === 'tap' && notification.data.event_id === """ + json.dumps(message.event_id) + """) {
                    performance.mark(""" + mark + """, {detail: original === document && composer.isConnected
                        && composer === find(document,'textarea[data-canon=composer]')});
                    void observer.then(handle => handle.remove());
                }
            });
        return true;
    })()""")
    sessions = traffic.sessions.copy()
    await replay(device, subscription, message, out.with_name(out.stem + "-banner.png"), tap=True)
    entries = "performance.getEntriesByName(" + mark + ")"
    await wait_for(view, entries + ".length === 1")
    assert await view.evaluate(entries + "[0].detail") is True
    assert await view.evaluate("location.href") == before and await chat(view) == current
    assert await view.evaluate("(()=>{" + FIND + "return find(document,'textarea[data-canon=composer]').value})()") == DRAFT
    assert await pending(view) == []
    await device.screenshot(out)
    assert traffic.sessions == sessions and traffic.switches == [SECONDARY, PRIMARY]
    assert not traffic.leaks and not traffic.sends


async def check_account_change(
    device: IOSDevice | AndroidDevice, view: PageView, traffic: CompanyTraffic, out: Path, subscription: PushSubscription,
    message: PushMessage, frontend_di: FrontendDi,
) -> PageView:
    pid = device.foreground_pid
    await check_ignored_tap(device, view, traffic, out.with_name(out.stem + "-repeat.png"), subscription, message)
    await replay(device, subscription, message, out.with_name(out.stem + "-delivered.png"), tap=False)
    await check_delivered(view, message.event_id)
    await profile_action(view, ".logout-btn")
    view = await open_view(device, pid, LOGIN_READY, view, origin=SHELL_ORIGIN)
    assert traffic.logouts == [subscription.push_subscription_id]
    assert not await PushSubscription.list_by_last_used_at_desc(subscription.user_id)
    assert await view.evaluate("!document.cookie.split('; ').some(c=>c.startsWith(" + json.dumps(AUTH_TOKEN_COOKIE + "=") + "))")
    unique = uuid4().hex[:10]
    async with member(frontend_di, unique, SECONDARY) as token:
        await sign_in(view, SHELL_ORIGIN, token, SECOND_ORIGIN + "/flows/")
        view = await open_view(device, pid, READY, view, origin=SECOND_ORIGIN)
        second = await chat(view)
        assert (second["userId"], second["companyId"]) == ("member_" + unique, SECONDARY)
        assert second["userId"] != subscription.user_id and DRAFTS not in await state(view)
        await wait_for(view, "window.__PLATFORM_BUS__.getState().pwa.pushRegistered")
        other, = await PushSubscription.list_by_last_used_at_desc(str(second["userId"]))
        assert bool(other.endpoint == subscription.endpoint)
        assert other.push_subscription_id != subscription.push_subscription_id
        await check_delivered(view, None)
        await check_ignored_tap(device, view, traffic, out.with_name(out.stem + "-previous.png"), subscription, message)
        assert not await PushSubscription.list_by_last_used_at_desc(subscription.user_id)
        return await restart_from_banner(
            device, view, traffic, out.with_name(out.stem + "-stale-cold.png"), subscription, message,
        )


async def verify_registered_timer(
    view: PageView, subscription: PushSubscription, traffic: CompanyTraffic, thread: str | None, *, since: int = 0,
) -> None:
    """Compare the current bridge, a completed HTTP request and the one persisted device."""
    phase = "activity_registration" if thread else "device_registration"
    async with asyncio.timeout(55):
        while True:
            rows = await PushSubscription.list_by_last_used_at_desc(subscription.user_id)
            assert len(rows) == 1
            row = rows[0]
            assert row.push_subscription_id == subscription.push_subscription_id
            if row.endpoint != subscription.endpoint or row.keys.get("app_id") != subscription.keys.get("app_id"):
                raise AssertionError("Activity changed its installation")
            if row.keys.get("timer_thread") == thread and any(
                item["route"] == phase and item.get("status") == 200 and "body_ms" in item for item in traffic.requests[since:]
            ):
                break
            await asyncio.sleep(.25)
    actual = await view.evaluate("window.Capacitor.Plugins.LinnexShell.timerRegistration()", await_promise=True)
    if thread and not row.keys.get("activity_token"):
        raise AssertionError("Missing persisted activity token")
    if (not thread and actual != {}) or row.keys != {**subscription.keys, **require_json_object(actual)}:
        raise AssertionError("Persisted keys do not match this device's current activity")


async def registered_device(device: IOSDevice | AndroidDevice, view: PageView, user_id: str) -> PushSubscription:
    await enable_notifications(device, view)
    async with asyncio.timeout(65):
        while not (subscriptions := await PushSubscription.list_by_last_used_at_desc(user_id)):
            await asyncio.sleep(.25)
    subscription, = subscriptions
    assert subscription.keys.get("app_id") == device.bundle
    if isinstance(device, AndroidDevice):
        assert subscription.platform == "android_native" and subscription.endpoint.startswith("fcm:")
        assert "LinnexRichPush/1" in (subscription.user_agent or "").split()
        # Verify each target against the actual token of this freshly installed APK.
        token = await registration_token(view)
        if token != subscription.keys["device_token"]:
            raise AssertionError("Subscription belongs to a different installation")
    else:
        assert subscription.platform == "ios_native" and subscription.endpoint.startswith("apns:")
    return subscription


async def notification_switch(
    device: IOSDevice | AndroidDevice, traffic: CompanyTraffic, flow_id: str, token: str, out: Path, probe: NotificationProbe, *, cold: bool,
) -> None:
    pid, view = await open_session(device, flow_id, token, entry=SHELL_ORIGIN)
    stopped = False
    try:
        first = await chat(view)
        assert first["companyId"] == PRIMARY and first["flowId"] == flow_id
        traffic.private_values = (flow_id, str(first["contextId"]))
        view = await switch(device, pid, view, SECOND_ORIGIN)
        assert (await chat(view))["companyId"] == SECONDARY
        subscription = await registered_device(device, view, str(first["userId"]))
        traffic.sessions.clear()
        if cold:
            await view.close()
            await stop_for_push(device)
            stopped = True
        meeting = None
        path = f"/flows/{flow_id}/session/{flow_id}:{first['contextId']}"

        if os.environ.get("LINNEX_SIM_ACTIVITY") == "1":
            assert isinstance(device, IOSDevice) and os.environ["LINNEX_SIM_PUSH"] == "apns"
            assert os.environ.get("LINNEX_SIM_OPEN_TIMER") == "1"
            assert set(subscription.keys) == {"app_id", "device_token"}
            event = uuid4().hex
            meeting = timer_meeting(event, subscription.user_id, PRIMARY, path)
            message = PushMessage.from_notification(
                event, meeting_reminder(meeting, path), company_id=PRIMARY, recipient_id=subscription.user_id,
            )
            async with device.banner(out.with_suffix(".banner.png"), traffic.begin_launch, traffic.foreground, timer=True):
                await probe.deliver_timer(traffic.product, message)
        else:
            message = await open_banner(device, first, out, subscription, traffic, probe)
        assert (pid != device.foreground_pid) == cold
        view = await traffic.open_destination(device, device.foreground_pid, ORIGIN, None if cold else view)
        assert await chat(view) == first
        assert traffic.sessions == [path]
        assert traffic.switches == [SECONDARY, PRIMARY]
        routes = [sample["route"] for sample in traffic.requests]
        navigation = [route for route in routes if route in ("switch", "destination")
                      or (str(route).startswith("/") and not str(route).endswith(".js"))]
        initial = ["/login", "/frontend/api/auth/me"] if cold else []
        assert navigation[:len(initial) + 2] == [*initial, "switch", "destination"]
        assert not {"/dashboard", "/flows/", "/frontend/api/companies/me"}.intersection(routes)
        assert navigation.count("/flows/api/auth/me") == 1
        assert navigation.count("/flows/api/companies/me") == 1
        assert navigation.count("/frontend/api/auth/me") == traffic.launch_reads == int(cold)
        assert not traffic.leaks and not traffic.sends
        await wait_for(view, "window.__PLATFORM_BUS__.getState().pwa.pushRegistered")
        refreshed, = await PushSubscription.list_by_last_used_at_desc(str(first["userId"]))
        assert refreshed.push_subscription_id == subscription.push_subscription_id
        if isinstance(device, AndroidDevice):
            await check_delivered(view, None)
        await device.screenshot(out.with_name(out.stem + "-notification.png"))
        if meeting is not None:
            assert isinstance(device, IOSDevice) and message and message.timer_thread()
            await verify_registered_timer(view, subscription, traffic, message.timer_thread())
            since = len(traffic.requests)
            await verify_remote_timer(device, view, message, out, meeting, lambda update: probe.deliver_timer(traffic.product, update))
            await verify_registered_timer(view, subscription, traffic, None, since=since)
            assert traffic.sessions == [path] and traffic.switches == [SECONDARY, PRIMARY]
            assert not traffic.leaks and not traffic.sends and await chat(view) == first
            return
        traffic.start = 0
        if message and cold:
            view = await restart_from_banner(
                device, view, traffic, out.with_name(out.stem + "-same-cold.png"), refreshed, message,
            )
            view = await revoked_banner(
                device, view, traffic, out.with_name(out.stem + "-revoked.png"), refreshed, message, probe.frontend,
            )
        elif message:
            view = await check_account_change(device, view, traffic, out, refreshed, message, probe.frontend)
    finally:
        traffic.save_launch(out)
        if not stopped or device.foreground_pid:
            await view.close()
            await device.terminate()


async def verify_restored_chat(
    view: PageView, traffic: CompanyTraffic, second: JsonObject, second_text: str,
    expected_models: list[list[str]], flow_id: str,
) -> None:
    traffic.verify_icon_launch()
    assert traffic.switches == [SECONDARY] and not traffic.leaks and not await pending(view)
    assert traffic.sends == 1 and traffic.attempted == traffic.uploaded and len(traffic.uploaded) == 3
    # The resumed Lara conversation offers model selection. Fail if the
    # picker silently lost its catalog or fetched each provider separately.
    assert await view.evaluate("(()=>{" + FIND + """
        const host = find(document,'platform-flow-ui');
        const pick = host.llmSelection;
        return [host.client.canSelectChatModel, !!find(document,'flow-ui-model-picker'), pick && [pick.provider, pick.model],
            host.modelOptions.map(({selection}) => [selection.provider, selection.model])];
    })()""") == [True, bool(expected_models), expected_models[0] if expected_models else None, expected_models]
    traffic.checkpoints["model_options"] = len(expected_models)
    traffic.checkpoints["launch_reads"] = traffic.launch_reads
    assert await chat(view) == second
    assert await view.evaluate("(()=>{" + FIND + """
        const field = find(document,'textarea[data-canon=composer]');
        const box = field.getBoundingClientRect();
        return document.visibilityState === 'visible' && field.matches(':read-write')
            && field.checkVisibility({visibilityProperty:true, opacityProperty:true})
            && box.width > 0 && box.height > 0 && box.top >= 0 && box.bottom <= innerHeight
            && !find(document,'#missing-files,.composer-file-chip,.cards a.fu-file')
            && field.value === """ + json.dumps(second_text) + """
    })()""")
    assert flow_id not in json.dumps(await state(view))


async def launch_with_delay(device: Device, traffic: CompanyTraffic, out: Path) -> str:
    """Hold two real responses. Retry must survive the entire chain of redirects."""
    login, profile = "/login", "/flows/api/auth/me"
    holds = traffic.response_holds
    holds.update({login: asyncio.Event(), profile: asyncio.Event()})
    try:
        async with asyncio.timeout(60), asyncio.TaskGroup() as group:
            launch = group.create_task(device.launch())
            for path in (login, profile):
                while path not in traffic.checkpoints:
                    await asyncio.sleep(.1)
                if path == login:
                    while not await device.retry_visible(title="Загрузка затянулась"):
                        await asyncio.sleep(.25)
                    traffic.mark("retry_visible")
                else:
                    assert await device.retry_visible(), "Retry disappeared during company navigation"
                    traffic.mark("retry_preserved")
                    await device.screenshot(out.with_name(out.stem + "-retry.png"))
                holds[path].set()
        return launch.result()
    finally:
        for event in holds.values():
            event.set()
        holds.clear()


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
        sent = traffic.sent_message(document)
        # The file artifact may precede the end of the stream. Delivery must survive
        # an interruption until then, even when the result is already visible.
        streaming = "find(document,'platform-flow-ui').store.streaming"
        result_at = time.monotonic()
        streaming_at_result = await view.evaluate("(()=>{" + FIND + "return " + streaming + "})()")
        assert isinstance(streaming_at_result, bool)
        await wait_for(view, streaming + " === false")
        await verify_turn(view, sent)
        settled_ms = round((time.monotonic() - result_at) * 1000)
        await device.screenshot(out)
        first = await chat(view)
        assert first["companyId"] == PRIMARY and first["flowId"] == flow_id
        draft = "A-" + flow_id
        await compose(view, draft)
        await attach_document(device, view, document)
        traffic.private_values = (flow_id, file_id, str(first["contextId"]), document.name)
        traffic.stage = "switch"
        view = await switch(device, pid, view, SECOND_ORIGIN)
        assert not traffic.leaks
        second = await chat(view)
        assert second["companyId"] == SECONDARY and second["userId"] == first["userId"]
        assert second["contextId"] != first["contextId"]
        assert DRAFTS not in await state(view)
        assert await pending(view) == []
        expected_models = await check_access(traffic, origin, first, file_id, owner)
        observed = [(provider, model) for provider, model in expected_models]
        if traffic.catalog is not None:
            assert sorted(observed) == traffic.catalog
        traffic.catalog_digest = fingerprint(observed)
        await select_first_model(device, view, expected_models, out)
        second_text = "B-" + str(second["contextId"])
        await compose(view, second_text)
        await wait_for_frame(view)
        saved = await state(view)
        assert second_text in str(saved[DRAFTS])
        if expected_models:
            choices = parse_json_object(str(saved["platform:core:flow_ui.llm_selection"]))
            provider, model = expected_models[0]
            assert list(choices.values()) == [{"provider": provider, "model": model}]
        for index in range(LAUNCHES + int(DELAYED_LAUNCH)):
            await view.close()
            await device.terminate()
            traffic.begin_launch()
            delayed = index == LAUNCHES
            traffic.stage = "delayed" if delayed else f"cold-{index + 1}"
            pid = await launch_with_delay(device, traffic, out) if delayed else await device.launch()
            traffic.mark("launch_return")
            view = await traffic.open_destination(device, pid, SECOND_ORIGIN)
            await verify_restored_chat(view, traffic, second, second_text, expected_models, flow_id)
            async with asyncio.timeout(15):
                _ = await traffic.realtime_ready.wait()
            traffic.mark("realtime_verified")
            traffic.checkpoints.update(await device.launch_timings(pid))
            if delayed:
                assert not await device.retry_visible()
                traffic.delayed_run = traffic.checkpoints.copy()
            else:
                traffic.cold_runs.append(traffic.checkpoints.copy())
            if LAUNCHES > 1:
                traffic.save_launch(out)
        traffic.checkpoints.update(streaming_at_result=int(streaming_at_result), result_to_verified_ms=settled_ms)
        await device.screenshot(out.with_name(out.stem + "-second.png"))
        traffic.stage = "return"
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
        await verify_turn(view, sent)
        await wait_for_frame(view)
        await device.screenshot(out.with_name(out.stem + "-return.png"))
        assert traffic.switches == [SECONDARY, PRIMARY]
        assert not traffic.leaks
        assert traffic.sends == 1 and traffic.attempted == traffic.uploaded and len(traffic.uploaded) == 3
        return file_id
    finally:
        traffic.save_launch(out)
        await view.close()
        await device.terminate()


def _launch_modes() -> list[bool]:
    mode = os.environ.get("LINNEX_SIM_COLD", "0")
    if mode == "both" and os.environ.get("LINNEX_SIM_PUSH") == "fcm":
        return [False, True]
    if mode not in {"0", "1"}:
        raise ValueError("Unexpected LINNEX_SIM_COLD")
    return [mode == "1"]


def _launch_name(cold: bool) -> str:
    return "restart" if cold else "background"


# The signed-in shell requests the task summary via Realtime on startup.
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.usefixtures("worktracker_http_service")
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.timeout(360)
@pytest.mark.parametrize("product", ["linnex", "agents"])
@pytest.mark.parametrize("cold", _launch_modes(), ids=_launch_name)
async def test_company(
    flows_ui: AppUI, frontend_ui: AppUI, unique_id: str, member_token: str,
    product: str, cold: bool, tmp_path: Path, frontend_di: FrontendDi, realtime_client_http: AsyncClient,
) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    device = native_device(directory, product, SECOND_ORIGIN, SHELL_ORIGIN)
    document = tmp_path / f"Policy-{unique_id}.docx"
    push = os.environ.get("LINNEX_SIM_PUSH")
    if not push:
        write_policy_document(document, 29)
    flow_id = flows_doc_flow_id("native", unique_id)
    traffic = CompanyTraffic(product=product)
    out = tmp_path / f"{product}.png"
    if push == "fcm":
        if not isinstance(device, AndroidDevice) or device.serial != "emulator-5586" or not (directory / f"{product}.apk").is_file():
            raise ValueError("Expected the disposable test installation")
        if cold and os.environ.get("LINNEX_SIM_COLD") == "both":
            # The background case signs in as another user. Start this case with an independent installation.
            if (await device.adb("emu", "avd", "name")).splitlines()[0] != "LinnexQA":
                raise ValueError("Unexpected emulator")
            assert await device.adb("shell", "pm", "clear", device.bundle) == "Success"
    if push and (evidence := os.environ.get("LINNEX_PUSH_EVIDENCE")):
        out = Path(evidence) / f"{product}-{_launch_name(cold)}.png"
    async with gateway(directory, frontend_ui, flows_ui, flow_id, traffic) as (_, origin):
        async with native_flow(device, origin, flow_id, member_token, document) as client:
            if push:
                assert isinstance(device, (IOSDevice, AndroidDevice))
                assert push in (("fcm",) if isinstance(device, AndroidDevice) else ("simctl", "apns"))
                probe = NotificationProbe(realtime_client_http, frontend_di)
                await notification_switch(device, traffic, flow_id, member_token, out, probe, cold=cold)
            else:
                # Leave time for the device, temporary catalog and server-side
                # session to be cleaned up before pytest's hard process timeout.
                async with catalog_entry() as catalog, asyncio.timeout(300), launch_load(frontend_ui, traffic):
                    traffic.catalog = catalog
                    file_id = await exercise(device, traffic, flows_company_origin(origin), flow_id, member_token, document, out, client)
                    await verify_download(client, file_id, document)
                if os.environ.get("LINNEX_SIM_LOAD") == "1":
                    traffic.save_launch(out)
                    assert traffic.background
                    assert all(row["lag_ms"] + max(row["brand_ms"], row["translations_ms"]) < 1000
                               for row in traffic.background), "Background request missed the one-second window"
    if not push:
        assert len(traffic.cold_runs) == LAUNCHES
        assert not traffic.disconnects, traffic.disconnects
        if traffic.catalog and LAUNCHES > 1:
            # Larger than the rounding error of two independently sampled intervals.
            assert any(run["history_catalog_overlap_ms"] > 2 for run in traffic.cold_runs)
        config = parse_json_object(Path("mobile/capacitor.config.json").read_bytes())
        retry = require_json_object(require_json_object(config["plugins"])["LinnexShell"])["retryMs"]
        assert isinstance(retry, int)
        if DELAYED_LAUNCH:
            delayed = traffic.delayed_run
            assert delayed["retry_visible"] < delayed["/flows/api/auth/me"] <= delayed["retry_preserved"]
            assert retry - 1 <= delayed["native_retry_ms"] - delayed["native_panel_ms"] < retry + 1000, delayed
        for run in traffic.cold_runs:
            assert run["native_retry_ms"] == 0, run
            assert 0 < run["native_first_route_ms"] < retry, run
            assert 0 < run["composer_lower_ms"] <= run["composer_upper_ms"] < retry, run
