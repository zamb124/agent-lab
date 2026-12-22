from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import override

from aiohttp import web

from apps.frontend.di import FrontendDi
from core.authz.company_sync import remove_company_member
from core.models.identity_models import Company, User
from core.push.models import PushSubscription
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.tokens import get_token_service
from tests.fixtures.auth import set_test_company_member_roles
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE
from tests.ui.desktop.native_chat import FIND
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.ios_webview import IOSDevice
from tests.ui.e2e.mobile_session import (
    SECOND_ORIGIN,
    Traffic,
    open_view,
    state,
    wait_for,
)
from tests.ui.e2e.native_catalog import Catalog
from tests.ui.e2e.native_delivery import (
    registration_token,
)
from tests.ui.e2e.native_device import Device, PageView
from tests.ui.e2e_worker import ui_e2e_company2_id, ui_e2e_company_id

PRIMARY = ui_e2e_company_id()


SECONDARY = ui_e2e_company2_id()


CHAT = "platform:core:flow_ui.mobile_chat"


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


async def chat(view: PageView) -> JsonObject:
    saved = (await state(view)).get(CHAT)
    assert isinstance(saved, str)
    record = parse_json_object(saved)
    assert await view.evaluate("(()=>{" + FIND + """
        const chat = find(document,'platform-flow-ui');
        return [chat.companyId, chat.contextId];
    })()""") == [record["companyId"], record["contextId"]]
    return record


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
