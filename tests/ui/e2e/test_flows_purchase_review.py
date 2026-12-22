"""S12. Два решения по одной редакции закупки в трёх пользовательских сессиях."""

import asyncio
from collections.abc import Awaitable, Callable
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from playwright.async_api import Page, expect

from apps.frontend.di import FrontendDi
from core.types import parse_json_object, require_json_object
from tests.fixtures.auth import Accounts
from tests.ui.desktop.native_chat import FIND, open_native_chat
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.e2e.worktracker_e2e_helpers import WORKTRACKER_API_PREFIX
from tests.ui.e2e_worker import ui_e2e_worker_id
from tests.ui.harness import AppUI
from tests.ui.personas import UiPersona, UiTestUser, ui_test_user_from_token

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180),
]


async def resolve(page: Page, tracker: AppUI, task: str, user_id: str, answer: str) -> None:
    url = tracker.origin + WORKTRACKER_API_PREFIX + "/work-items/" + task
    detail = await page.request.get(url)
    assert detail.ok, detail.status
    item = parse_json_object(await detail.body())
    assert require_json_object(item["assignment"])["user_ids"] == [user_id]
    result = await page.request.post(url + "/complete", data={"resolution_text": answer})
    assert result.ok, result.status
    answer_data = require_json_object(parse_json_object(await result.body())["resolution"])
    assert require_json_object(answer_data["resolved_by"])["user_id"] == user_id


async def check_native(
    page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str,
) -> str:
    app = await open_native_chat(origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(70):
            while not await app.driver.execute(FIND + """
                const button = find(document,'button[data-action="resume-session"]:enabled');
                if (!button) return false;
                button.click();
                return true;
            """):
                await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                if (find(document, 'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                const feed = find(document,'.task-feed');
                const last = feed?.querySelector('article.task:last-of-type');
                const refresh = last?.querySelector('button[data-action="refresh"]:enabled');
                if (!refresh || last.querySelectorAll('.fu-alert').length !== 2) return false;
                refresh.click();
                return true;
            """, [context]):
                await asyncio.sleep(.25)
            while True:
                fid = await app.driver.execute(FIND + """
                    const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                    if (!last?.querySelector('.fu-alert[data-tone="success"]')
                            || !last.querySelector('.fu-alert[data-tone="danger"]')) return null;
                    return last.querySelector('a.fu-file')?.dataset.fileId;
                """)
                if isinstance(fid, str) and fid:
                    return fid
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "purchase-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_purchase_review(
    flows_ui: AppUI, frontend_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, unique_id: str, auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
    accounts: Accounts, frontend_di: FrontendDi, ui_authenticated_page_factory: Callable[[str], Awaitable[Page]],
) -> None:
    page = ui_page_system
    third = (await accounts.primary.company.provision(
        frontend_di, user_id=f"ui_reviewer_{ui_e2e_worker_id()}", name="Finance Reviewer", roles=["member"],
    )).token
    finance_page = await ui_authenticated_page_factory(third)
    manager = ui_user_system_member.user_id
    finance = ui_test_user_from_token(UiPersona.SYSTEM_MEMBER, third).user_id
    assert manager and finance and manager != finance
    flow_id = flows_doc_flow_id("purchase", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "purchase_review", "name": flow_id},
    )
    assert installed.ok, installed.status
    last = page.locator(".task-feed article.task").last
    refresh = last.locator('button[data-action="refresh"]')

    async def submit(amount: int) -> tuple[str, str]:
        await flows_chat_send_message(page, f"Север\nД-{unique_id}\n{amount}")
        await last.locator('[data-action="prepare"]').click(timeout=25_000)
        _ = await page.locator("#fu-manager").select_option(manager)
        if amount == 99999:
            _ = await page.locator("#fu-finance").select_option(manager)
            await page.locator('[data-action="submit"]').click()
            await expect(last).to_contain_text("двух разных сотрудников", timeout=20_000)
            await expect(page.locator('a[href^="/worktracker/tasks/"]')).to_have_count(0)
            await last.locator('[data-action="prepare"]').click()
            _ = await page.locator("#fu-manager").select_option(manager)
        _ = await page.locator("#fu-finance").select_option(finance)
        _ = await page.screenshot(path=tmp_path / "purchase-web.png")
        await page.locator('[data-action="submit"]').click()
        await expect(refresh).to_be_visible(timeout=25_000)
        links = last.locator('a[href^="/worktracker/tasks/"]')
        await expect(links).to_have_count(2)
        one = await links.first.get_attribute("href")
        two = await links.last.get_attribute("href")
        assert one and two and one != two
        return one.split("/")[-1], two.split("/")[-1]

    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        first, late = await submit(99999)
        await resolve(ui_page_system_member, worktracker_ui, first, manager, "Согласовано")
        current, second = await submit(100000)
        assert len({first, late, current, second}) == 4
        await resolve(finance_page, worktracker_ui, late, finance, "Согласовано")
        await resolve(ui_page_system_member, worktracker_ui, current, manager, "Согласовано")
        await refresh.click()
        await expect(last).to_contain_text("Нет решения · Финансы", timeout=25_000)
        await expect(page.locator("a.fu-file")).to_have_count(0)
        await resolve(finance_page, worktracker_ui, second, finance, "Отклонено")
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        fid = await check_native(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context)
        response = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{fid}")
        assert response.ok, response.status
        with ZipFile(BytesIO(await response.body())) as archive:
            text = "".join(ElementTree.fromstring(archive.read("word/document.xml")).itertext())
            assert all(part in text for part in ("Закупка отклонена", current, second, "версия 2", "Согласовано", "Отклонено"))
            assert first not in text and late not in text
    finally:
        _ = await page.screenshot(path=tmp_path / "purchase-state.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
