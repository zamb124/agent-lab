"""Ответ оператора на отдельной странице и отправка формы через транспорт HITL."""

from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.async_api import Page, Request, expect

from core.types import parse_json_object, require_json_array, require_json_object
from tests.ui.desktop.proxy import TcpProxy
from tests.ui.e2e.flows_e2e_helpers import flows_api_delete_flow
from tests.ui.e2e.hitl_e2e_bridge import (
    HITL_COMPOSER_SELECTOR,
    hitl_api_assert_turn_role,
    hitl_api_get_conversation,
    hitl_assert_work_item_open,
    hitl_create_custom_ui_flow,
    hitl_form_submit_interface_config,
    hitl_host_composer_interface_config,
    hitl_start_via_a2a,
    hitl_wait_work_item_terminal,
)
from tests.ui.e2e.worktracker_e2e_helpers import (
    WORKTRACKER_API_PREFIX,
    worktracker_claim_task,
    worktracker_hitl_attach_file,
    worktracker_hitl_click_send_and_assert_http,
    worktracker_hitl_embedded_chat,
    worktracker_open_task_page,
)
from tests.ui.harness import AppUI

_ = os.environ.setdefault("UI_E2E_USE_LVH_ME", "1")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.usefixtures("hitl_demo_ready", "taskiq_worker")
@pytest.mark.timeout(360)
@pytest.mark.parametrize("mode", ["single_reply", "takeover"])
async def test_hitl_operator_offline(
    flows_ui: AppUI, worktracker_ui: AppUI, ui_mobile_page: Page, auth_token_system: str,
    unique_id: str, mode: str, tmp_path: Path,
) -> None:
    """Один ответ оператора при отключении до нажатия и потере ответа HTTP после записи."""
    flow_id = f"hitl_offline_{unique_id}"
    title = f"HITL {unique_id}"
    reply = f"Проверили заявку {unique_id}"
    await hitl_create_custom_ui_flow(
        flows_ui.origin, auth_token_system, flow_id=flow_id, mode=mode,
        interface=hitl_host_composer_interface_config(), title=title,
    )
    page = ui_mobile_page
    proxy = TcpProxy()
    sent: list[Request] = []
    uploads: list[Request] = []

    def observe(request: Request) -> None:
        if request.method != "POST":
            return
        path = urlsplit(request.url).path
        if "/uploads/" in path and path.endswith("/complete"):
            uploads.append(request)
        if path in (item + "/complete", conversation + "/messages") or (
            path == f"/flows/api/v1/{flow_id}" and parse_json_object(request.post_data or "")["method"]
            in ("SendMessage", "SendStreamingMessage")
        ):
            sent.append(request)

    try:
        item_id = await hitl_start_via_a2a(
            flows_ui.origin, auth_token_system, flow_id=flow_id, text=f"start {unique_id}", title_contains=title,
        )
        item = f"{WORKTRACKER_API_PREFIX}/work-items/{item_id}"
        conversation = f"/flows/api/v1/hitl/{item_id}/conversation"
        target = item + "/complete" if mode == "single_reply" else conversation + "/messages"
        _ = await proxy.start("127.0.0.1", worktracker_ui.spec.port)
        ui = AppUI(replace(worktracker_ui.spec, port=proxy.port))
        editor = await worktracker_open_task_page(page, ui, item_id)
        await worktracker_claim_task(page, editor)
        await expect(editor.locator("worktracker-detail-inspector")).to_have_count(0)
        await expect(page.get_by_role("button", name="Свойства", exact=True)).to_have_count(1)
        chat = await worktracker_hitl_embedded_chat(editor)
        finish = editor.get_by_role("button", name="Завершить задачу", exact=True)
        await expect(page.locator("worktracker-detail-header platform-button[icon-only][icon='check']")).to_have_count(0)
        if mode == "takeover":
            await expect(finish).to_be_enabled()
        else:
            await expect(finish).to_have_count(0)
        field = chat.locator(HITL_COMPOSER_SELECTOR)
        await expect(field).to_be_editable(timeout=30_000)
        send = chat.get_by_role("button", name="Ответить и завершить" if mode == "single_reply" else "Отправить", exact=True)
        await field.fill("Проверили")
        await expect(send).to_be_enabled()
        page.on("request", observe)
        await page.context.set_offline(True)
        await field.fill(reply)
        attachment = tmp_path / "receipt.txt"
        _ = attachment.write_text(reply, encoding="utf-8")
        await worktracker_hitl_attach_file(editor, str(attachment))
        remove = chat.get_by_role("button", name=f"Убрать {attachment.name}", exact=True)
        await expect(remove.locator("svg")).to_be_visible()
        await expect(remove).to_have_css("width", "44px")
        await expect(remove).to_have_css("height", "44px")
        await remove.tap()
        await expect(chat.locator(".composer-file-chip")).to_have_count(0)
        await expect(field).to_have_value(reply)
        await worktracker_hitl_attach_file(editor, str(attachment))
        await field.press("Enter")
        await expect(send).to_be_disabled()
        await expect(field).to_have_value(reply)
        await expect(field).to_be_editable()
        await expect(chat.locator(".offline-note")).to_be_visible()
        if mode == "takeover":
            await expect(finish).to_be_disabled()
        await field.scroll_into_view_if_needed()
        await expect(send).to_be_in_viewport(ratio=1)
        await expect(chat.locator(".offline-note")).to_be_in_viewport(ratio=1)
        _ = await page.screenshot(path=tmp_path / f"{mode}-offline.png")
        assert not sent and not uploads
        await page.context.set_offline(False)
        await expect(send).to_be_enabled()
        if mode == "takeover":
            await expect(finish).to_be_enabled()
        await expect(field).to_have_value(reply)
        await expect(chat.locator(".offline-note")).to_have_count(0)
        await expect(chat.locator(".composer-file-chip")).to_contain_text(attachment.name)
        assert not sent and not uploads
        proxy.hold_next_stream(f"POST {target} ".encode(), at="before-body")
        await send.tap()
        _ = await asyncio.wait_for(proxy.intercepted.wait(), timeout=30)
        assert b" 200 " in proxy.first_event, proxy.first_event
        read_path = item if mode == "single_reply" else conversation
        async with page.expect_response(
            lambda response: response.request.method == "GET" and urlsplit(response.url).path == read_path,
            timeout=30_000,
        ) as receipt:
            await page.context.set_offline(True)
            proxy.break_network()
            checking = chat.get_by_text("Когда сеть вернётся, проверим, дошло ли сообщение.", exact=True)
            if mode == "single_reply":
                # Событие Worktracker с результатом может опередить потерю тела HTTP.
                result = editor.locator(".wt-resolution-text").filter(has_text=reply)
                await expect(checking.or_(result).first).to_be_visible(timeout=15_000)
                await expect(chat.locator(".composer button.send:enabled")).to_have_count(0)
            else:
                await expect(checking).to_be_visible(timeout=15_000)
                await expect(send).to_be_disabled()
                await expect(finish).to_be_disabled()
            proxy.heal_network()
            await page.context.set_offline(False)
        delivered = await receipt.value
        assert delivered.status == 200
        snapshot = parse_json_object(await delivered.body())
        assert snapshot["work_item_id"] == item_id
        await hitl_api_assert_turn_role(flows_ui.origin, auth_token_system, item_id, reply, "operator")
        if mode == "single_reply":
            await hitl_wait_work_item_terminal(worktracker_ui.origin, auth_token_system, item_id)
            await expect(field).to_have_count(0, timeout=30_000)
        else:
            await hitl_assert_work_item_open(worktracker_ui.origin, auth_token_system, item_id)
            await expect(finish).to_be_enabled()
            await expect(send).to_be_disabled()
            await expect(field).to_have_value("")
            await expect(field).to_be_editable()
            await field.fill("Следующее сообщение")
            await expect(send).to_be_enabled()
        await expect(chat.locator(".composer .error")).to_have_count(0)
        (post,) = sent
        assert len(uploads) == 1
        assert proxy.matched_requests == 1
        assert urlsplit(post.url).path == target
        body = parse_json_object(post.post_data or "")
        history = await hitl_api_get_conversation(flows_ui.origin, auth_token_system, item_id)
        turns = require_json_array(history["turns"])
        (turn,) = [require_json_object(t) for t in turns if require_json_object(t)["role"] == "operator"]
        assert turn["text"] == reply
        (file_id,) = require_json_array(turn["file_ids"])
        assert isinstance(file_id, str) and file_id
        if mode == "takeover":
            assert turn in require_json_array(snapshot["turns"])
            assert body["file_ids"] == [file_id]
            assert turn["message_id"] == f"hitl-op:{body['idempotency_key']}"
        else:
            completed = await page.request.get(worktracker_ui.origin + item)
            assert completed.ok
            saved = parse_json_object(await completed.body())
            assert saved["state"] == "done"
            resolution = require_json_object(saved["resolution"])
            assert snapshot["resolution"] == resolution
            assert resolution["resolution_id"] == body["resolution_id"]
            (saved_file,) = require_json_array(resolution["files"])
            assert require_json_object(saved_file)["file_id"] == file_id
    finally:
        page.remove_listener("request", observe)
        await page.context.set_offline(False)
        await proxy.close()
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(360)
@pytest.mark.usefixtures("hitl_demo_ready", "taskiq_worker")
async def test_hitl_custom_form_submit_is_operator_ask(
    flows_ui: AppUI,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    flow_id = f"hitl_c2_{unique_id}"
    title = f"HITL form {unique_id}"
    reply = f"form-ask {unique_id}"
    await hitl_create_custom_ui_flow(
        flows_ui.origin,
        auth_token_system,
        flow_id=flow_id,
        mode="takeover",
        interface=hitl_form_submit_interface_config(),
        title=title,
    )
    work_item_id = await hitl_start_via_a2a(
        flows_ui.origin,
        auth_token_system,
        flow_id=flow_id,
        text=f"start {unique_id}",
        title_contains=title,
    )
    wt_page = ui_page_system
    editor = await worktracker_open_task_page(wt_page, worktracker_ui, work_item_id)
    await worktracker_claim_task(wt_page, editor)
    chat = await worktracker_hitl_embedded_chat(editor)
    field = chat.locator('[data-block-id="note-field"] input[type="text"]').first
    await expect(field).to_be_visible(timeout=30_000)
    await field.fill(reply)
    submit = chat.locator('[data-block-id="submit"] button').first
    await expect(submit).to_be_enabled(timeout=10_000)
    await worktracker_hitl_click_send_and_assert_http(wt_page, submit)
    # Ход оператора из формы — строки «подпись блока: значение» (operatorTurnFromAction).
    await hitl_api_assert_turn_role(
        flows_ui.origin, auth_token_system, work_item_id, f"Reply: {reply}", "operator"
    )
    await hitl_assert_work_item_open(worktracker_ui.origin, auth_token_system, work_item_id)
