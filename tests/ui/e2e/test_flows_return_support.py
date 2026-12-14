"""S05. Заявитель и оператор в разных сессиях, две настоящие очереди."""

import asyncio
import re
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from core.types import parse_json_object, require_json_array, require_json_object
from tests.ui.desktop.native_chat import FIND, open_native_chat
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.e2e.hitl_e2e_bridge import hitl_operator_claim_and_complete
from tests.ui.e2e.worktracker_e2e_helpers import WORKTRACKER_API_PREFIX
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(210),
]


async def ensure_queue(page: Page, api: str, slug: str, member: str) -> str:
    url = api + "/work-queues"
    res = await page.request.get(url)
    assert res.ok
    rows = require_json_array(parse_json_object(await res.body())["items"])
    queue = next((row for row in rows if isinstance(row, dict) and row.get("work_queue_slug") == slug), None)
    if not queue:
        created = await page.request.post(url, data={"name": "Возврат · " + slug, "slug": slug})
        assert created.ok, (created.status, (await created.text())[:140])
        queue = parse_json_object(await created.body())
    qid = queue["work_queue_id"]
    assert isinstance(qid, str)
    result = await page.request.post(f"{url}/{qid}/members", data={
        "member": {"actor_kind": "user", "user_id": member}, "role": "member",
    })
    assert result.ok or result.status == 409, result.status
    return qid


async def create_case(page: Page, api: str, title: str) -> str:
    result = await page.request.post(api + "/work-items", data={"title": title})
    assert result.ok, result.status
    wid = parse_json_object(await result.body())["work_item_id"]
    assert isinstance(wid, str)
    return wid


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "native_window_slot")
async def test_return_support(
    flows_ui: AppUI, frontend_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, unique_id: str, auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page, member = ui_page_system, ui_page_system_member
    uid, token = ui_user_system_member.user_id, ui_user_system_member.token
    assert uid and token
    api = worktracker_ui.origin + WORKTRACKER_API_PREFIX
    queues = [await ensure_queue(page, api, slug, uid) for slug in ("returns", "returns_senior")]
    assert queues[0] != queues[1]
    flow_id = flows_doc_flow_id("support", unique_id)
    my_case = await create_case(page, api, "Повторная оплата " + unique_id)
    secret = "Чужая заявка " + unique_id
    other = await create_case(member, api, secret)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "return_support", "name": flow_id},
    )
    assert installed.ok, (installed.status, (await installed.text())[:200])
    last = page.locator(".task-feed article.task").last
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await flows_chat_send_message(page, f"/worktracker/tasks/{other}\n5001")
        await expect(last).to_contain_text("не найдена", timeout=20_000)
        await expect(last).not_to_contain_text(secret)
        await expect(last.locator('[data-action="dispute"]')).to_have_count(0)
        for i, amount in enumerate((5000, 5001)):
            await flows_chat_send_message(page, f"/worktracker/tasks/{my_case}\n{amount}")
            await expect(last).to_contain_text(("Первая линия", "Старший специалист")[i], timeout=22_000)
            await last.locator('[data-action="dispute"]').click()
            banner = page.locator(".input-required-banner")
            await expect(banner).to_be_visible(timeout=25_000)
            badge = banner.locator("platform-work-item-badge[work-item-id]")
            wid = await badge.get_attribute("work-item-id", timeout=8_000)
            assert wid
            result = await member.request.get(f"{api}/work-items/{wid}")
            assert result.ok, result.status
            item = parse_json_object(await result.body())
            assert require_json_object(item["assignment"])["work_queue_id"] == queues[i]
            assert my_case in str(item["title"]) and str(amount) in str(item["title"])
            assert item["kind"] == "operator_handoff" and item["blocking"]
            _ = await page.screenshot(path=tmp_path / f"support-queue-{i}.png")
            answer = f"Проверили обращение на {amount} ₽. Ждём подтверждения банка."
            await hitl_operator_claim_and_complete(worktracker_ui.origin, token, wid, answer)
            await expect(banner).to_have_count(0, timeout=30_000)
            await expect(page.locator(".task-feed").get_by_text(answer, exact=True)).to_have_count(1, timeout=22_000)
            await expect(page.locator(".bubble.operator .author").last).to_have_text(
                re.compile(r"^(Оператор|Operator)")
            )
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        app = await open_native_chat(frontend_ui.origin, page, flow_id, tmp_path, unused_tcp_port)
        try:
            async with asyncio.timeout(60):
                while not await app.driver.execute(FIND + """
                    const button = find(document,'button[data-action="resume-session"]:enabled');
                    if (!button) return false;
                    button.click();
                    return true;
                """):
                    await asyncio.sleep(.25)
                while not await app.driver.execute(FIND + """
                    if (find(document,'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                    const feed = find(document,'.task-feed');
                    if (feed?.querySelectorAll('.bubble.operator .author').length !== 2) return false;
                    const text = feed.textContent;
                    return [5000,5001].every(n => text?.split('Проверили обращение на ' + n + ' ₽').length === 2);
                """, [context]):
                    await asyncio.sleep(.25)
        finally:
            _ = (tmp_path / "support-desktop.png").write_bytes(await app.driver.screenshot())
            await app.close()
    finally:
        _ = await page.screenshot(path=tmp_path / "support-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
