"""S06. Публичный тариф, ручное подтверждение и новые редакции DOCX."""

import asyncio
from pathlib import Path

import pytest
from docx import Document
from playwright.async_api import Page, expect

from tests.ui.desktop.native_chat import FIND, open_native_chat
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.harness import AppUI

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180),
]


async def approve_price(page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str) -> None:
    app = await open_native_chat(origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(80):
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
                const last = feed?.querySelector('article.task:last-of-type');
                const metrics = last?.querySelectorAll('.fu-metric .value');
                if (metrics?.length !== 2 || !metrics[0].textContent.includes('1500.00 RUB')
                        || !metrics[1].textContent.includes('1800.00 RUB')) return false;
                const action = last.querySelector('button[data-action="accept"]:enabled');
                if (!action) return false;
                const box = action.getBoundingClientRect();
                const visible = feed.getBoundingClientRect();
                return box.height > 0 && box.bottom <= visible.bottom && box.top >= visible.top;
            """, [context]):
                await asyncio.sleep(.25)
            _ = (tmp_path / "tariff-desktop.png").write_bytes(await app.driver.screenshot())
            _ = await app.driver.execute(FIND + """
                find(document,'.task-feed').querySelector('article.task:last-of-type [data-action="accept"]').click();
            """)
            while not await app.driver.execute(FIND + """
                const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                return last?.textContent.includes('Цена подтверждена · 1800.00 RUB');
            """):
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "tariff-decision.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_price_watch(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("tariff", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "price_watch", "name": flow_id},
    )
    assert installed.ok, installed.status
    last = page.locator(".task-feed article.task").last

    async def upload(tariff: str, heading: bool) -> None:
        path = tmp_path / f"Тарифы-{unique_id}.docx"
        doc = Document()
        if heading:
            _ = doc.add_heading("Обновлённое предложение", level=1)
        _ = doc.add_paragraph(tariff)
        doc.save(str(path))
        await page.locator("flow-ui-conversation input[type=file]").set_input_files(path)
        await flows_chat_send_message(page, "Север\nКоманда")

    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await upload("Команда 1 500 ₽ / месяц", False)
        await expect(last.locator(".fu-metric")).to_contain_text("1500.00 RUB", timeout=25_000)
        await last.locator('[data-action="accept"]').click()
        await expect(last).to_contain_text("Цена подтверждена", timeout=15_000)
        await upload("Команда 1500,00 RUB / месяц", True)
        await expect(last).to_contain_text("Цена не изменилась", timeout=25_000)
        await expect(last.locator(".fu-metric")).to_have_count(0)
        await upload("Команда по запросу", False)
        await expect(last).to_contain_text("Не удалось выделить одну цену", timeout=25_000)
        await upload("Команда 1800 ₽ / месяц", True)
        await expect(last.locator(".fu-metric")).to_have_count(2, timeout=25_000)
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        await approve_price(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context)
        _ = await page.reload()
        await flows_chat_wait_ready(page)
        await expect(last).to_contain_text("Цена подтверждена · 1800.00 RUB", timeout=25_000)
        await upload("Команда 1800 ₽ / месяц", True)
        await expect(last).to_contain_text("Цена не изменилась", timeout=25_000)
    finally:
        _ = await page.screenshot(path=tmp_path / "tariff-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker")
async def test_price_watch_public(
    flows_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str, tmp_path: Path,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("publicrates", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "price_watch", "name": flow_id},
    )
    assert installed.ok, installed.status
    last = page.locator(".task-feed article.task").last
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await flows_chat_send_message(page, "https://n8n.io/pricing/\nStarter")
        await expect(last.locator(".fu-metric")).to_contain_text("EUR / месяц · оплата за год", timeout=28_000)
        await expect(last.locator("a.fu-link")).to_have_attribute("href", "https://n8n.io/pricing/")
        _ = await page.screenshot(path=tmp_path / "tariff-public.png")
        await last.locator('[data-action="accept"]').click()
        await last.locator('[data-action="check"]').click(timeout=15_000)
        await expect(last).to_contain_text("Цена не изменилась", timeout=25_000)
    finally:
        _ = await page.screenshot(path=tmp_path / "tariff-status.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
