from __future__ import annotations

import asyncio
import json
import os
import ssl
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from aiohttp import (
    ClientConnectionError,
    ClientConnectionResetError,
    ClientSession,
    DummyCookieJar,
    WSServerHandshakeError,
    web,
)

from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.fixtures.tcp_proxy import TcpProxy
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE
from tests.ui.centrifugo_ws_proxy import relay_centrifugo
from tests.ui.desktop.native_chat import FIND
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_loopback,
)
from tests.ui.e2e.ios_webview import IOSDevice
from tests.ui.e2e.native_device import Device, PageView
from tests.ui.e2e_worker import ui_e2e_scope_headers, ui_e2e_subdomain, ui_e2e_subdomain_company2
from tests.ui.harness import AppUI

PORT = int(os.environ.get("LINNEX_SIM_PORT", "19483"))


ORIGIN = f"https://{ui_e2e_subdomain()}.lvh.me:{PORT}"


SECOND_ORIGIN = f"https://{ui_e2e_subdomain_company2()}.lvh.me:{PORT}"


SHELL_ORIGIN = f"https://lvh.me:{PORT}"


CHAT_DATABASE = "platform:core:flow_ui.recovery"


def native_device(directory: Path, product: str, *origins: str) -> Device:
    serial = (directory / "udid").read_text().strip()
    platform = "android" if serial.startswith("emulator-") else "ios"
    catalog = parse_json_object(Path("mobile/config/products.json").read_bytes())
    bundle = require_json_object(catalog[product])[platform]
    assert isinstance(bundle, str)
    return AndroidDevice(serial, bundle, ORIGIN, *origins) if platform == "android" else IOSDevice(serial, bundle)


async def state(view: PageView) -> JsonObject:
    """Read the actual persisted data independently of the running app's store."""
    source = """new Promise((resolve, reject) => {
        const request = indexedDB.open(""" + json.dumps(CHAT_DATABASE) + """);
        request.onupgradeneeded = () => request.transaction.abort();
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
            const db = request.result;
            const rows = db.transaction('records').objectStore('records').getAll();
            rows.onsuccess = () => resolve(Object.fromEntries(rows.result.map(row => [row.key,row.value])));
            rows.onerror = () => reject(rows.error);
            db.close();
        };
    })"""
    return require_json_object(await view.evaluate(source, await_promise=True))


async def pending(view: PageView) -> list[object]:
    return [parse_json_object(str(value))["messageId"] for key, value in (await state(view)).items()
            if key.startswith("platform:core:flow_ui.delivery:")]


@dataclass
class Traffic:
    realtime_ready: asyncio.Event = field(default_factory=asyncio.Event)
    commands: list[JsonObject] = field(default_factory=list)
    launches: list[str] = field(default_factory=list)
    attempted: list[str] = field(default_factory=list)
    uploaded: list[str] = field(default_factory=list)
    disconnects: list[dict[str, str | int]] = field(default_factory=list)
    response_holds: dict[str, asyncio.Event] = field(default_factory=dict)

    def observe(self, request: web.Request, flow_id: str, body: bytes) -> dict[str, str | int] | None:
        path = request.path
        if path == f"/flows/api/v1/{flow_id}" and request.method == "POST":
            self.commands.append(parse_json_object(body))
        if path.startswith("/flows/api/v1/files/uploads"):
            self.attempted.append(request.method + " " + path)
        if path in ("/login", "/dashboard", "/flows/", f"/flows/{flow_id}", "/frontend/api/companies/me") or (
            path.startswith(("/frontend/api/auth/", "/flows/api/auth/"))
        ):
            self.launches.append(path)
        return None

    def sent_message(self, document: Path | None) -> JsonObject:
        (command,) = [r for r in self.commands if r["method"] == "SendStreamingMessage"]
        sent = require_json_object(require_json_object(command["params"])["message"])
        if document:
            text, attachment = [require_json_object(part) for part in require_json_array(sent["parts"])]
            assert text["text"] == "срок ВОЗВРАТА"
            assert attachment["filename"] == document.name and attachment["url"]
        return sent

    def verify(self, flow_id: str, files: bool) -> None:
        # First login actually needs both pieces of configuration, in either order.
        assert self.launches[:2] == ["/login", "/frontend/api/auth/me"]
        assert sorted(self.launches[2:4]) == ["/frontend/api/auth/demo/status", "/frontend/api/auth/providers"]
        initial = [f"/flows/{flow_id}", "/flows/api/auth/me"]
        resume = ["/login", "/frontend/api/auth/me", "/flows/", "/flows/api/auth/me"]
        assert self.launches[4:] == initial + resume * (4 if files else 2)
        assert [r["method"] for r in self.commands if r["method"] in ("SendMessage", "SendStreamingMessage")] == ["SendStreamingMessage"]
        # Only the deliberate interruption before forwarding the first POST may be unmatched.
        assert self.attempted == (["POST /flows/api/v1/files/uploads", *self.uploaded] if files else [])
        assert len(self.uploaded) == (3 if files else 0)


def native_frontend_port(frontend: AppUI) -> int:
    return int(os.environ.get("LINNEX_SIM_FRONTEND_PORT", frontend.spec.port))


@asynccontextmanager
async def gateway(
    directory: Path, frontend: AppUI, flows: AppUI, flow_id: str, traffic: Traffic,
) -> AsyncGenerator[tuple[TcpProxy, AppUI]]:
    """Loopback TLS for the native WebViews. Forward bytes and credentials to the real services."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(directory / "cert.pem", directory / "key.pem")
    proxy = TcpProxy()
    # Allow isolated instances of the real services alongside a shared test stack.
    frontend_port = native_frontend_port(frontend)
    # Use the same deployment for the WebView, document setup and independent
    # access checks, even when a different build is running on the shared port.
    if port_override := os.environ.get("LINNEX_SIM_FLOWS_PORT"):
        flows = AppUI(replace(flows.spec, port=int(port_override)))
    _ = await proxy.start("127.0.0.1", flows.spec.port)
    async with ClientSession(cookie_jar=DummyCookieJar(), auto_decompress=False) as client:
        async def forward(request: web.Request) -> web.StreamResponse:
            if "https://" + request.host not in (ORIGIN, SECOND_ORIGIN, SHELL_ORIGIN):
                raise web.HTTPForbidden()
            if request.path == "/realtime/connection/websocket":
                if request.headers.get("Origin") != "https://" + request.host:
                    raise web.HTTPForbidden()
                return await relay_centrifugo(request, connected=traffic.realtime_ready.set)
            port = proxy.port if request.path.startswith(("/flows", "/static/flows/")) else frontend_port
            body = await request.read()
            started = time.monotonic()
            sample = traffic.observe(request, flow_id, body)
            headers = {k: v for k, v in request.headers.items() if k.lower() not in {"connection", "transfer-encoding", "content-length"}}
            headers.update(ui_e2e_scope_headers())
            headers["X-Forwarded-Proto"] = "https"
            async with client.request(
                request.method, f"http://127.0.0.1:{port}{request.raw_path}", headers=headers, data=body, allow_redirects=False,
            ) as upstream:
                # Backpressure only. Preserve the actual upstream status, headers and bytes.
                if release := traffic.response_holds.get(request.path):
                    _ = await release.wait()
                if sample is not None:
                    sample.update(status=upstream.status, headers_ms=round((time.monotonic() - started) * 1000))
                if request.path.startswith("/flows/api/v1/files/uploads") and 200 <= upstream.status < 300:
                    traffic.uploaded.append(request.method + " " + request.path)
                response = web.StreamResponse(status=upstream.status)
                for name, value in upstream.headers.items():
                    if name.lower() not in {"connection", "transfer-encoding", "keep-alive"}:
                        response.headers.add(name, value)
                phase = "headers"
                try:
                    _ = await response.prepare(request)
                    phase = "body"
                    async for part in upstream.content.iter_any():
                        await response.write(part)
                except ClientConnectionResetError:
                    # Do not mask transport failures or record tenant URLs, cookies or payloads.
                    traffic.disconnects.append({
                        "route": sample["route"] if sample else "other", "phase": phase,
                        **{k: v for k, v in (sample or {}).items() if k in ("asset", "stage")},
                        "method": request.method, "status": upstream.status,
                        "elapsed_ms": round((time.monotonic() - started) * 1000),
                    })
                    raise
                if sample is not None:
                    sample["body_ms"] = round((time.monotonic() - started) * 1000)
                return response

        app = web.Application()
        _ = app.router.add_route("*", "/{tail:.*}", forward)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", PORT, ssl_context=ctx).start()
            yield proxy, flows
        finally:
            await proxy.close()
            await runner.cleanup()


async def open_view(device: Device, pid: str, ready: str, view: PageView | None = None, *, origin: str = ORIGIN) -> PageView:
    """A navigation can replace the initial capacitor:// inspector target."""
    condition = ("(()=>{" + FIND + "return location.origin===" + json.dumps(origin)
                 + " && window.Capacitor?.isPluginAvailable?.('LinnexShell') && (" + ready + ")})()")
    async with asyncio.timeout(75):
        while True:
            try:
                if view is None:
                    view = await device.attach(pid)
                while not await view.evaluate(condition):
                    await asyncio.sleep(.25)
                return view
            except (asyncio.IncompleteReadError, ConnectionError, ClientConnectionError, WSServerHandshakeError, TimeoutError):
                if view:
                    await view.close()
                    view = None
                await asyncio.sleep(.3)
            except BaseException:
                if view:
                    await view.close()
                raise


async def wait_for(view: PageView, condition: str, timeout: int = 30) -> None:
    async with asyncio.timeout(timeout):
        while not await view.evaluate("(()=>{" + FIND + "return " + condition + "})()"):
            await asyncio.sleep(.25)


async def compose(view: PageView, text: str) -> None:
    assert await view.evaluate("(()=>{" + FIND + """
        const field = find(document,'textarea[data-canon=composer]');
        field.value = """ + json.dumps(text) + """;
        field.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true}));
        return true;
    })()""")


async def send(view: PageView, proxy: TcpProxy | None = None) -> None:
    assert await view.evaluate("(()=>{" + FIND + """
        const button = find(document,'.composer button.send');
        if (!button || button.disabled) return false;
        button.click();
        return true;
    })()""")
    if proxy:
        _ = await asyncio.wait_for(proxy.intercepted.wait(), 50)


async def attach_document(device: Device, view: PageView, document: Path) -> None:
    if isinstance(device, AndroidDevice):
        assert await view.evaluate("(()=>{" + FIND + """
            find(document,'.composer button.icon-btn:has(+ input[type=file])').click();
            return true;
        })()""")
    await device.choose(document.name)
    await wait_for(view, "!!find(document,'.composer .composer-file-chip')")
    assert await view.evaluate("(()=>{" + FIND + """
        const root = find(document, 'flow-ui-conversation').shadowRoot;
        const files = root.querySelectorAll('.composer .composer-file-chip');
        return files.length === 1 && files[0].textContent.includes(""" + json.dumps(document.name) + """)
            && !root.querySelector('#missing-files') && !root.querySelector('.send').disabled;
    })()""")
    saved = (await state(view)).get("platform:core:flow_ui.mobile_drafts")
    assert isinstance(saved, str) and document.name not in saved
    (draft,) = parse_json_object(saved).values()
    record = require_json_object(draft)
    assert set(record) == {"text", "count", "selection"} and record["count"] == 1


async def wait_for_frame(view: PageView) -> None:
    # The DOM can be ready before the compositor shows the restored text.
    _ = await view.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))", await_promise=True)


async def verify_turn(view: PageView, sent: JsonObject) -> None:
    assert await view.evaluate("(()=>{" + FIND + "return find(document,'platform-flow-ui').contextId})()") == sent["contextId"]
    history_ids = (
        "(()=>{" + FIND + "const chat=find(document,'platform-flow-ui');return chat.store.task("
        + json.dumps(sent["taskId"]) + ").history.filter(m=>m.role==='ROLE_USER').map(m=>m.messageId)})()"
    )
    assert await view.evaluate(history_ids) == [sent["messageId"]]
    assert await pending(view) == []


async def verify_document(view: PageView, uploads: list[str]) -> str:
    await wait_for(view, "!!find(document,'.cards a.fu-file') && !!find(document,'.task-feed .fu-alert')", 190)
    await wait_for_frame(view)
    file_id = await view.evaluate("(()=>{" + FIND + """
        const root = find(document,'flow-ui-conversation').shadowRoot;
        const cards = root.querySelectorAll('.cards a.fu-file');
        const results = root.querySelectorAll('.task-feed .fu-alert');
        if (cards.length !== 1 || results.length !== 1 || !results[0].textContent.includes('29 дней')) return null;
        for (const element of [cards[0], results[0]]) {
            const box = element.getBoundingClientRect();
            if (!element.checkVisibility({opacityProperty: true, visibilityProperty: true})
                || box.width <= 0 || box.height <= 0 || box.top < 0 || box.bottom > innerHeight) return null;
        }
        return cards[0].getAttribute('data-file-id');
    })()""")
    assert isinstance(file_id, str) and file_id
    init, part, complete = uploads
    assert init == "POST /flows/api/v1/files/uploads"
    assert part.startswith("PUT /flows/api/v1/files/uploads/") and part.endswith("/parts/1")
    assert complete == "POST " + part[4:].removesuffix("/parts/1") + "/complete"
    assert "platform:core:flow_ui.mobile_drafts" not in await state(view)
    return file_id


ICONS_READY = """function iconsReady(root) {
    const icons = root.querySelectorAll('platform-icon[name]');
    return icons.length > 0 && [...icons].every(icon => icon.shadowRoot?.querySelector('svg'));
}"""


LOGIN_READY = "(() => {" + ICONS_READY + """
    if (location.pathname !== '/login' || document.readyState !== 'complete') return false;
    const root = find(document, 'auth-modal')?.shadowRoot;
    const providers = root?.querySelector('.providers');
    return !!providers?.querySelector('button.provider-button:enabled platform-icon[name]')
        && !providers.querySelector('.provider-button--skeleton') && iconsReady(root);
})()"""


async def sign_in(login: PageView, entry: str, token: str, target: str) -> None:
    try:
        # Seed the test owner's cookie once. The relaunched process has no injected state.
        cookie = json.dumps(f"{AUTH_TOKEN_COOKIE}={token}; Domain=lvh.me; Path=/; Secure; SameSite=Lax; Max-Age=1800")
        assert await login.evaluate(
            "(()=>{if(location.origin!==" + json.dumps(entry) + ")return false;document.cookie=" + cookie
            + ";setTimeout(()=>location.replace(" + json.dumps(target) + "),0);return true})()"
        )
    except BaseException:
        await login.close()
        raise


async def open_session(device: Device, flow_id: str, token: str, *, entry: str = ORIGIN) -> tuple[str, PageView]:
    pid = await device.launch()
    login = await open_view(device, pid, LOGIN_READY, origin=entry)
    if entry == SHELL_ORIGIN:
        # Inspect the fresh launcher origin without opening or creating a database.
        try:
            # Both clients load the real frontend here. Keep billing read-only even on a direct visit.
            assert await login.evaluate("""(() => {
                const registry = customElements.get('frontend-app').factories;
                const names = registry.map(factory => factory.name);
                return ['subscription', 'history', 'usage'].every(name => names.includes('frontend/billing_' + name))
                    && !names.includes('frontend/billing_topup') && !names.includes('frontend/billing_plan_change')
                    && !customElements.get('frontend-topup-modal');
            })()""")
            databases = await login.evaluate("indexedDB.databases().then(items => items.map(item => item.name))", await_promise=True)
            assert CHAT_DATABASE not in require_json_array(databases)
        except BaseException:
            await login.close()
            await device.terminate()
            raise
    await sign_in(login, entry, token, ORIGIN + "/flows/" + flow_id)
    session = await open_view(device, pid, "location.pathname.startsWith(" + json.dumps("/flows/" + flow_id + "/session/")
                              + ") && !!find(document,'textarea[data-canon=composer]')", login)
    return pid, session


def native_flows_client(origin: str, token: str) -> ClientSession:
    base_url, headers = flows_loopback(origin)
    return ClientSession(
        base_url, cookies={AUTH_TOKEN_COOKIE: token}, headers=ui_e2e_scope_headers() | headers,
    )


@asynccontextmanager
async def native_flow(
    device: Device, flows: AppUI, flow_id: str, token: str, *, bundle_id: Literal["policy_reader", "return_support"],
) -> AsyncGenerator[ClientSession]:
    origin = flows.origin
    names = {"policy_reader": "Чтение правил", "return_support": "Поддержка по возвратам"}
    bundle = {"bundle_id": bundle_id, "name": names[bundle_id]}
    async with native_flows_client(origin, token) as client:
        try:
            async with client.post(f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", json=bundle, allow_redirects=False) as response:
                assert response.status == 200
                _ = await response.read()
            yield client
        finally:
            if isinstance(device, AndroidDevice) and device.port:
                await device.terminate()
            await flows_api_delete_flow(origin, token, flow_id)


async def verify_download(client: ClientSession, file_id: str, document: Path) -> None:
    async with client.get("/flows/api/v1/files/download/" + file_id, allow_redirects=False) as response:
        assert response.status == 200 and await response.read() == document.read_bytes()
