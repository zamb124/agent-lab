"""Opt-in native E2E. Run with the mobile resume targets on a disposable simulator."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from core.types import parse_json_object, require_json_array, require_json_object
from tests.fixtures.tcp_proxy import TcpProxy
from tests.ui.desktop.native_chat import FIND
from tests.ui.e2e.flows_e2e_helpers import (
    flows_doc_flow_id,
    write_policy_document,
)
from tests.ui.e2e.mobile_session import (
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
    verify_turn,
    wait_for,
    wait_for_frame,
)
from tests.ui.e2e.native_device import Device, PageView
from tests.ui.harness import AppUI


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
            assert await pending(view) == []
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
                && !root.querySelector('.composer .composer-file-chip') && root.querySelector('#missing-files').textContent.includes('1');
        })()""")
        if not during_upload:
            await device.screenshot(document.with_suffix(".png"))
    await attach_document(device, view, document)
    return view, pid


# The modal mounts before its provider list. Navigating away at that point
# aborts real icon requests and hides a broken sign-in screen from the test.


async def restart(
    device: Device, flow_id: str, token: str, proxy: TcpProxy,
    traffic: Traffic, screenshot: Path, document: Path | None,
) -> str | None:
    pid, session = await open_session(device, flow_id, token)
    try:
        address = await session.evaluate("location.href")
        assert isinstance(address, str)
        await compose(session, "срок ВОЗВРАТА" if document else "When can I expect a reply?")
        assert await pending(session) == []
        if document:
            session, pid = await recover_draft(device, session, pid, document, address, proxy)
            assert traffic.uploaded == []
        proxy.hold_next_stream(b'"SendStreamingMessage"', at="before-first-event")
        await send(session, proxy)
        sent = traffic.sent_message(document)
        frame = require_json_object(parse_json_object(proxy.first_event)["result"])
        task = require_json_object(frame["task"])
        assert (task["id"], task["contextId"]) == (sent["taskId"], sent["contextId"])
        history = [require_json_object(t) for t in require_json_array(task["history"])]
        assert [t["messageId"] for t in history if t["role"] == "ROLE_USER"] == [sent["messageId"]]
        assert await pending(session) == [sent["messageId"]]
        await device.terminate()
    finally:
        proxy.break_network()
        proxy.heal_network()
        await session.close()
    before = len(traffic.commands)
    relaunched_pid = await device.launch()
    assert pid != relaunched_pid
    # History can be restored while the submitted task is still running on a worker.
    restored = await open_view(
        device, relaunched_pid, "!!find(document,'platform-flow-ui')?.store?.task(" + json.dumps(sent["taskId"]) + ")",
    )
    try:
        assert await restored.evaluate("location.href") == address
        await verify_turn(restored, sent)
        assert "ListTasks" in [r["method"] for r in traffic.commands[before:]]
        assert proxy.matched_requests == 1
        file_id = None
        if document:
            file_id = await verify_document(restored, traffic.uploaded)
        else:
            await wait_for(restored, """
                !!find(document,'platform-work-item-picker')?.shadowRoot?.querySelector('h3.heading')
                && !!find(document,'flow-ui-turn-toasts')
            """.strip(), 190)
            await wait_for_frame(restored)
            assert await restored.evaluate("(()=>{" + FIND + """
                const root = find(document, 'platform-flow-ui').shadowRoot;
                const feedback = root.querySelector('flow-ui-turn-toasts').getBoundingClientRect();
                const status = root.querySelector('.statusbar').getBoundingClientRect();
                const heading = find(document, 'platform-work-item-picker').shadowRoot.querySelector('h3.heading');
                const title = heading.getBoundingClientRect();
                return heading.checkVisibility({opacityProperty: true, visibilityProperty: true})
                    && title.width > 0 && title.height > 0 && title.top >= 0 && title.bottom < feedback.top
                    && feedback.height > 0 && status.height > 0 && feedback.bottom <= status.top;
            })()""")
        await device.screenshot(screenshot)
        await verify_turn(restored, sent)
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
    flows_ui: AppUI, frontend_ui: AppUI, unique_id: str, auth_token_system: str,
    product: str, tmp_path: Path,
) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    device = native_device(directory, product)
    files = os.environ.get("LINNEX_SIM_FILES") == "1"
    document = tmp_path / f"Policy-{unique_id}.docx" if files else None
    if document:
        write_policy_document(document, 29)
    flow_id = flows_doc_flow_id("native", unique_id)
    traffic = Traffic()
    async with gateway(directory, frontend_ui, flows_ui, flow_id, traffic) as (proxy, flows):
        async with native_flow(
            device, flows, flow_id, auth_token_system, bundle_id="policy_reader" if document else "return_support",
        ) as client:
            file_id = await restart(device, flow_id, auth_token_system, proxy, traffic, tmp_path / f"{product}.png", document)
            if document:
                assert file_id
                await verify_download(client, file_id, document)

        # A stale bookmark must not trap the user on a blank screen on every launch.
        pid = await device.launch()
        try:
            picker = await open_view(device, pid, "!!find(document,'flows-catalog-list[mode=picker]')")
            try:
                assert "platform:core:flow_ui.mobile_chat" not in await state(picker)
                assert await pending(picker) == []
                assert proxy.matched_requests == 1
            finally:
                await picker.close()
        finally:
            await device.terminate()
    traffic.verify(flow_id, files)
