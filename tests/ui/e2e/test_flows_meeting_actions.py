"""S02. Согласование одного поручения и проверка из учётной записи исполнителя."""

import asyncio
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from playwright.async_api import Page, expect

from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.ui.desktop.native_chat import CHAT_CLIENTS, FIND, open_native_chat, send_native_message
from tests.ui.e2e.flows_e2e_helpers import (
    InstallFlowBundle,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_open_chat_page,
)
from tests.ui.e2e.worktracker_e2e_helpers import WORKTRACKER_API_PREFIX
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(150),
]


async def native_assignment(
    page: Page, home: AppUI, flow_id: str, tmp_path: Path, port: int, notes: str, user: str,
) -> str:
    app = await open_native_chat(home.origin, page, flow_id, tmp_path, port)
    try:
        await send_native_message(app, notes)
        async with asyncio.timeout(80):
            while not await app.driver.execute(FIND + """
                const choice = find(document, 'button[data-action="prepare_task"]:enabled');
                if (!choice || !find(document, 'a.fu-file')) return false;
                choice.click();
                return true;
            """):
                await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                const person = find(document, '#fu-person');
                const due = find(document, '#fu-due');
                if (!find(document, 'button[data-action="create_task"]:enabled')) return false;
                if (!person || due?.value !== '2026-12-18') return false;
                if (!Array.from(person.options).some(option => option.value === arguments[0])) return false;
                person.value = arguments[0];
                person.dispatchEvent(new Event('change', {bubbles:true}));
                return true;
            """, [user]):
                await asyncio.sleep(.25)
            _ = (tmp_path / "meeting-desktop.png").write_bytes(await app.driver.screenshot())
            _ = await app.driver.execute(FIND + """
                find(document, 'button[data-action="create_task"]:enabled').click();
            """)
            while True:
                link = await app.driver.execute(FIND + """
                    const card = find(document, 'article[data-state="TASK_STATE_COMPLETED"] a.fu-link[href*="/worktracker/tasks/"]');
                    if (!card) return null;
                    const feed = card.closest('.task-feed');
                    return card.getBoundingClientRect().bottom <= feed.getBoundingClientRect().bottom ? card.href : null;
                """)
                if isinstance(link, str):
                    return link
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "meeting-receipt.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
@pytest.mark.parametrize("client", CHAT_CLIENTS)
async def test_meeting_actions(
    flows_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, install_flow_bundle: InstallFlowBundle, tmp_path: Path,
    client: str, frontend_ui: AppUI, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    user = ui_user_system_member.user_id
    assert user
    flow_id = await install_flow_bundle("meeting_actions", "meeting")
    meeting = "https://example.org/meeting/" + flow_id
    quote = "Ира пришлёт смету в пятницу."
    notes = f"2026-12-14 {meeting}\n{quote}\nИра проверит договор завтра.\nКогда запуск?"
    url = worktracker_ui.origin + WORKTRACKER_API_PREFIX + "/work-items"

    async def inbox() -> list[JsonObject]:
        response = await ui_page_system_member.request.get(url, params={"assignee_user_id": user})
        assert response.ok, response.status
        items = require_json_array(parse_json_object(await response.body())["items"])
        return [require_json_object(item) for item in items if isinstance(item, dict) and meeting in str(item["description"])]

    try:
        if client == "desktop":
            assert await inbox() == []
            href = await native_assignment(page, frontend_ui, flow_id, tmp_path, unused_tcp_port, notes, user)
            task, = await inbox()
            assert href == f"{frontend_ui.origin}/worktracker/tasks/{task['work_item_id']}"
            assert task["title"] == quote
            assert require_json_object(task["assignment"])["user_ids"] == [user]
            assert datetime.fromisoformat(str(task["due_date"])) == datetime.fromisoformat("2026-12-18T18:00:00+03:00")
            return
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await flows_chat_send_message(page, notes)
        choices = page.locator('button[data-action="prepare_task"]')
        await expect(choices).to_have_count(2, timeout=30_000)
        card = page.locator("a.fu-file").filter(has_text=".docx")
        fid = await card.get_attribute("data-file-id")
        assert fid
        response = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{fid}")
        assert response.ok, response.status
        with ZipFile(BytesIO(await response.body())) as archive:
            text = "".join(ElementTree.fromstring(archive.read("word/document.xml")).itertext())
            assert all(part in text for part in (meeting, quote, "проверит договор", "Открытые вопросы", "Когда запуск?"))
        await expect(choices.first).to_be_enabled()
        await expect(page.locator("platform-breadcrumbs[slot=breadcrumbs]")).to_have_attribute(
            "current-label", "2026-12-14 example.org",
        )
        header = page.locator("page-header.chat-topbar")
        tools = page.locator("platform-flow-ui .top-actions")
        title_box, tools_box = await header.bounding_box(), await tools.bounding_box()
        assert title_box and tools_box
        assert title_box["x"] + title_box["width"] <= tools_box["x"]
        _ = await page.screenshot(path=tmp_path / "meeting-choices.png", animations="disabled")
        await choices.last.click()
        due = page.locator("#fu-due")
        await expect(due).to_have_value("2026-12-15", timeout=20_000)
        await page.locator('button[data-page-id="dialog"]').click()
        await expect(choices.first).to_be_visible()
        assert await inbox() == []
        await choices.first.click()
        await expect(due).to_have_value("2026-12-18", timeout=20_000)
        await expect(page.locator('[data-card="action_preview"] p')).to_have_text(quote)
        await expect(page.locator("a.fu-link")).to_have_attribute("href", meeting)
        person = page.locator("#fu-person")
        await expect(person).to_have_value("")
        _ = await person.select_option(user)
        title = "Отправить смету заказчику"
        await page.locator("#fu-title").fill(title)
        submit = page.locator('[data-action="create_task"]')
        await expect(submit).to_be_enabled()
        viewport = page.viewport_size
        assert viewport
        for width in (390, 320):
            await page.set_viewport_size({"width": width, "height": 844})
            await expect(submit).to_be_in_viewport()
            assert await submit.evaluate("(el) => el.getBoundingClientRect().right <= innerWidth")
            _ = await page.screenshot(path=tmp_path / f"meeting-{width}.png", animations="disabled")
        await page.set_viewport_size(viewport)
        await expect(header).to_be_in_viewport()
        _ = await page.screenshot(path=tmp_path / "meeting-review.png", animations="disabled")
        await due.fill("2026-12-12")
        await submit.click()
        await expect(page.get_by_text("Срок раньше встречи", exact=False).first).to_be_visible(timeout=20_000)
        assert await inbox() == []
        await due.fill("2026-12-18")
        await expect(submit).to_be_enabled()
        _ = await submit.evaluate("button => { button.click(); button.click(); }")
        await expect(page.get_by_text("Задача создана ·", exact=False).first).to_be_visible(timeout=25_000)
        item, = await inbox()
        assert item["title"] == title and quote in str(item["description"])
        assert "договор" not in str(item["description"])
        assert require_json_object(item["assignment"])["user_ids"] == [user]
        assert datetime.fromisoformat(str(item["due_date"])) == datetime.fromisoformat("2026-12-18T18:00:00+03:00")
        await expect(page.locator(f'a[href="/worktracker/tasks/{item["work_item_id"]}"]')).to_be_in_viewport()
        _ = await page.screenshot(path=tmp_path / "meeting-created.png", animations="disabled")
        await choices.first.click()
        await expect(page.get_by_text("Повтора нет", exact=False).first).to_be_visible(timeout=25_000)
        await flows_chat_send_message(page, notes)
        await expect(choices).to_have_count(4, timeout=30_000)
        await choices.nth(2).click()
        await expect(page.locator(".assistant-response").filter(has_text="Повтора нет")).to_have_count(2, timeout=20_000)
        assert len(await inbox()) == 1
    finally:
        if client == "web":
            _ = await page.screenshot(path=tmp_path / "meeting-result.png")
