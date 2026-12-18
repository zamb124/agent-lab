"""Opt-in native E2E. Run with the mobile resume targets on a disposable simulator."""

from __future__ import annotations

import asyncio
import json
import os
import ssl
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import (
    ClientConnectionError,
    ClientSession,
    DummyCookieJar,
    WSServerHandshakeError,
    web,
)
from playwright.async_api import Page

from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE
from tests.ui.desktop.native_chat import FIND
from tests.ui.desktop.proxy import TcpProxy
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_doc_flow_id,
    write_policy_document,
)
from tests.ui.e2e.ios_webview import IOSDevice
from tests.ui.e2e.native_device import Device, PageView
from tests.ui.e2e_worker import ui_e2e_scope_headers, ui_e2e_subdomain
from tests.ui.harness import AppUI

PORT = 19483
ORIGIN = f"https://{ui_e2e_subdomain()}.lvh.me:{PORT}"
PENDING = """Object.keys(localStorage)
    .filter(key => key.startsWith('platform:core:flow_ui.delivery:'))
    .map(key => JSON.parse(localStorage.getItem(key)).messageId)"""


@asynccontextmanager
async def gateway(
    directory: Path, frontend: AppUI, flows: AppUI, flow_id: str, requests: list[JsonObject], uploads: list[str],
) -> AsyncGenerator[TcpProxy]:
    """Loopback TLS for the native WebViews. Forward bytes and credentials to the real services."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(directory / "cert.pem", directory / "key.pem")
    proxy = TcpProxy()
    _ = await proxy.start("127.0.0.1", flows.spec.port)
    async with ClientSession(cookie_jar=DummyCookieJar(), auto_decompress=False) as client:
        async def forward(request: web.Request) -> web.StreamResponse:
            if request.host != ORIGIN.split("//")[1]:
                raise web.HTTPForbidden()
            port = proxy.port if request.path.startswith(("/flows", "/static/flows/")) else frontend.spec.port
            body = await request.read()
            if request.path == f"/flows/api/v1/{flow_id}" and request.method == "POST":
                requests.append(parse_json_object(body))
            headers = {k: v for k, v in request.headers.items() if k.lower() not in {"connection", "transfer-encoding", "content-length"}}
            headers.update(ui_e2e_scope_headers())
            headers["X-Forwarded-Proto"] = "https"
            async with client.request(
                request.method, f"http://127.0.0.1:{port}{request.raw_path}", headers=headers, data=body, allow_redirects=False,
            ) as upstream:
                if request.path.startswith("/flows/api/v1/files/uploads") and 200 <= upstream.status < 300:
                    uploads.append(request.method + " " + request.path)
                response = web.StreamResponse(status=upstream.status)
                for name, value in upstream.headers.items():
                    if name.lower() not in {"connection", "transfer-encoding", "keep-alive"}:
                        response.headers.add(name, value)
                _ = await response.prepare(request)
                async for part in upstream.content.iter_any():
                    await response.write(part)
                return response

        app = web.Application()
        _ = app.router.add_route("*", "/{tail:.*}", forward)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", PORT, ssl_context=ctx).start()
            yield proxy
        finally:
            await proxy.close()
            await runner.cleanup()


async def open_view(device: Device, pid: str, ready: str, view: PageView | None = None) -> PageView:
    """A navigation can replace the initial capacitor:// inspector target."""
    condition = ("(()=>{" + FIND + "return location.origin===" + json.dumps(ORIGIN)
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


async def send(view: PageView, proxy: TcpProxy) -> None:
    assert await view.evaluate("(()=>{" + FIND + """
        const button = find(document,'.composer button.send');
        if (!button || button.disabled) return false;
        button.click();
        return true;
    })()""")
    _ = await asyncio.wait_for(proxy.intercepted.wait(), 50)


async def attach_document(device: Device, view: PageView, document: Path) -> None:
    if isinstance(device, AndroidDevice):
        assert await view.evaluate("(()=>{" + FIND + """
            find(document,'.composer button.icon-btn:has(+ input[type=file])').click();
            return true;
        })()""")
    await device.choose(document.name)
    await wait_for(view, "!!find(document,'.composer-file-chip')")
    assert await view.evaluate("(()=>{" + FIND + """
        const root = find(document, 'flow-ui-conversation').shadowRoot;
        const files = root.querySelectorAll('.composer-file-chip');
        return files.length === 1 && files[0].textContent.includes(""" + json.dumps(document.name) + """)
            && !root.querySelector('#missing-files') && !root.querySelector('.send').disabled;
    })()""")
    saved = await view.evaluate("localStorage.getItem('platform:core:flow_ui.mobile_drafts')")
    assert isinstance(saved, str) and document.name not in saved
    (draft,) = parse_json_object(saved).values()
    record = require_json_object(draft)
    assert set(record) == {"text", "count", "selection"} and record["count"] == 1


async def recover_draft(
    device: Device, view: PageView, pid: str, document: Path, address: str, proxy: TcpProxy,
) -> tuple[PageView, str]:
    await device.stage(document)
    for during_upload in (False, True):
        try:
            await attach_document(device, view, document)
            if during_upload:
                proxy.hold_next_stream(b"POST /flows/api/v1/files/uploads HTTP", at="before-request")
                await send(view, proxy)
                assert proxy.matched_requests == 1
            assert await view.evaluate(PENDING) == []
            await device.terminate()
        finally:
            if during_upload:
                proxy.break_network()
                proxy.heal_network()
            await view.close()
        previous = pid
        pid = await device.launch()
        assert previous != pid
        view = await open_view(device, pid, "!!find(document,'#missing-files')")
        assert await view.evaluate("location.href") == address
        assert await view.evaluate("(()=>{" + FIND + """
            const root = find(document, 'flow-ui-conversation').shadowRoot;
            const field = root.querySelector('textarea[data-canon=composer]');
            field.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true, cancelable:true}));
            return field.value === 'срок ВОЗВРАТА' && root.querySelector('.send').disabled
                && !root.querySelector('.composer-file-chip') && root.querySelector('#missing-files').textContent.includes('1');
        })()""")
        if not during_upload:
            await device.screenshot(document.with_suffix(".png"))
    await attach_document(device, view, document)
    return view, pid


async def verify_document(view: PageView, uploads: list[str]) -> str:
    await wait_for(view, "!!find(document,'.cards a.fu-file') && !!find(document,'.task-feed .fu-alert')", 190)
    file_id = await view.evaluate("(()=>{" + FIND + """
        const root = find(document,'flow-ui-conversation').shadowRoot;
        const cards = root.querySelectorAll('.cards a.fu-file');
        const results = root.querySelectorAll('.task-feed .fu-alert');
        if (cards.length !== 1 || results.length !== 1 || !results[0].textContent.includes('29 дней')) return null;
        return cards[0].getAttribute('data-file-id');
    })()""")
    assert isinstance(file_id, str) and file_id
    init, part, complete = uploads
    assert init == "POST /flows/api/v1/files/uploads"
    assert part.startswith("PUT /flows/api/v1/files/uploads/") and part.endswith("/parts/1")
    assert complete == "POST " + part[4:].removesuffix("/parts/1") + "/complete"
    assert await view.evaluate("localStorage.getItem('platform:core:flow_ui.mobile_drafts') === null")
    return file_id


async def restart(
    device: Device, flow_id: str, token: str, proxy: TcpProxy,
    requests: list[JsonObject], screenshot: Path, document: Path | None, uploads: list[str],
) -> str | None:
    pid = await device.launch()
    login = await open_view(device, pid, "location.pathname==='/login' && document.readyState==='complete'")
    try:
        # Seed the test owner's cookie once. The relaunched process has no injected state.
        cookie = json.dumps(f"{AUTH_TOKEN_COOKIE}={token}; Path=/; Secure; SameSite=Lax; Max-Age=1800")
        assert await login.evaluate(
            "(()=>{if(location.origin!==" + json.dumps(ORIGIN) + ")return false;document.cookie=" + cookie
            + ";setTimeout(()=>location.replace(" + json.dumps("/flows/" + flow_id) + "),0);return true})()"
        )
    except BaseException:
        await login.close()
        raise
    session = await open_view(device, pid, "location.pathname.startsWith(" + json.dumps("/flows/" + flow_id + "/session/")
                              + ") && !!find(document,'textarea[data-canon=composer]')", login)
    try:
        address = await session.evaluate("location.href")
        assert isinstance(address, str)
        assert await session.evaluate("(()=>{" + FIND + """
            const field = find(document,'textarea[data-canon=composer]');
            field.value = """ + json.dumps("срок ВОЗВРАТА" if document else "When can I expect a reply?") + """;
            field.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true}));
            return true;
        })()""")
        assert await session.evaluate(PENDING) == []
        if document:
            session, pid = await recover_draft(device, session, pid, document, address, proxy)
            assert uploads == []
        proxy.hold_next_stream(b'"SendStreamingMessage"', at="before-first-event")
        await send(session, proxy)
        (command,) = [r for r in requests if r["method"] == "SendStreamingMessage"]
        sent = require_json_object(require_json_object(command["params"])["message"])
        if document:
            text, attachment = [require_json_object(part) for part in require_json_array(sent["parts"])]
            assert text["text"] == "срок ВОЗВРАТА"
            assert attachment["filename"] == document.name and attachment["url"]
        frame = require_json_object(parse_json_object(proxy.first_event)["result"])
        task = require_json_object(frame["task"])
        assert (task["id"], task["contextId"]) == (sent["taskId"], sent["contextId"])
        history = [require_json_object(t) for t in require_json_array(task["history"])]
        assert [t["messageId"] for t in history if t["role"] == "ROLE_USER"] == [sent["messageId"]]
        assert await session.evaluate(PENDING) == [sent["messageId"]]
        await device.terminate()
    finally:
        proxy.break_network()
        proxy.heal_network()
        await session.close()
    before = len(requests)
    relaunched_pid = await device.launch()
    assert pid != relaunched_pid
    # History can be restored while the submitted task is still running on a worker.
    restored = await open_view(
        device, relaunched_pid, "!!find(document,'platform-flow-ui')?.store?.task(" + json.dumps(sent["taskId"]) + ")",
    )
    try:
        assert await restored.evaluate("location.href") == address
        assert await restored.evaluate("(()=>{" + FIND + "return find(document,'platform-flow-ui').contextId})()") == sent["contextId"]
        history_ids = (
            "(()=>{" + FIND + "const chat=find(document,'platform-flow-ui');return chat.store.task("
            + json.dumps(sent["taskId"]) + ").history.filter(m=>m.role==='ROLE_USER').map(m=>m.messageId)})()"
        )
        assert await restored.evaluate(history_ids) == [sent["messageId"]]
        assert await restored.evaluate(PENDING) == []
        assert "ListTasks" in [r["method"] for r in requests[before:]]
        assert proxy.matched_requests == 1
        file_id = None
        if document:
            file_id = await verify_document(restored, uploads)
        else:
            await wait_for(restored, "!!find(document,'platform-work-item-picker') && !!find(document,'flow-ui-turn-toasts')", 190)
            assert await restored.evaluate("(()=>{" + FIND + """
                const root = find(document, 'platform-flow-ui').shadowRoot;
                const feedback = root.querySelector('flow-ui-turn-toasts').getBoundingClientRect();
                const status = root.querySelector('.statusbar').getBoundingClientRect();
                return feedback.height > 0 && status.height > 0 && feedback.bottom <= status.top;
            })()""")
        await device.screenshot(screenshot)
        assert await restored.evaluate(history_ids) == [sent["messageId"]]
        assert [r["method"] for r in requests if r["method"] in ("SendMessage", "SendStreamingMessage")] == ["SendStreamingMessage"]
        assert proxy.matched_requests == 1
        return file_id
    finally:
        await restored.close()
        await device.terminate()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.timeout(360)
@pytest.mark.parametrize("product", ["linnex", "agents"])
async def test_resume(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str,
    product: str, tmp_path: Path,
) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    serial = (directory / "udid").read_text().strip()
    platform = "android" if serial.startswith("emulator-") else "ios"
    files = os.environ.get("LINNEX_SIM_FILES") == "1"
    document = tmp_path / f"Policy-{unique_id}.docx" if files else None
    if document:
        write_policy_document(document, 29)
    catalog = parse_json_object(Path("mobile/config/products.json").read_bytes())
    bundle = require_json_object(catalog[product])[platform]
    assert isinstance(bundle, str)
    device: Device = AndroidDevice(serial, bundle) if platform == "android" else IOSDevice(serial, bundle)
    flow_id = flows_doc_flow_id("native", unique_id)
    response = await ui_page_system.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "policy_reader", "name": "Чтение правил"} if document else {"bundle_id": "return_support", "name": "Поддержка по возвратам"},
    )
    assert response.ok, response.status
    requests: list[JsonObject] = []
    uploads: list[str] = []
    async with gateway(directory, frontend_ui, flows_ui, flow_id, requests, uploads) as proxy:
        try:
            file_id = await restart(device, flow_id, auth_token_system, proxy, requests, tmp_path / f"{product}.png", document, uploads)
            if document:
                assert file_id
                original = await ui_page_system.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}")
                assert original.ok and await original.body() == document.read_bytes()
        finally:
            if isinstance(device, AndroidDevice) and device.port:
                await device.terminate()
            await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)

        # A stale bookmark must not trap the user on a blank screen on every launch.
        pid = await device.launch()
        try:
            picker = await open_view(device, pid, "!!find(document,'flows-catalog-list[mode=picker]')")
            try:
                assert await picker.evaluate("localStorage.getItem('platform:core:flow_ui.mobile_chat') === null")
                assert await picker.evaluate(PENDING) == []
                assert proxy.matched_requests == 1
            finally:
                await picker.close()
        finally:
            await device.terminate()
