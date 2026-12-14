"""S04. Живые RSS, ссылки в Word и повторное чтение в Desktop."""

import asyncio
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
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
    pytest.mark.timeout(200),
]


async def links_from_word(page: Page, origin: str, fid: str) -> set[str]:
    response = await page.request.get(f"{origin}/flows/api/v1/files/download/{fid}")
    assert response.ok, response.status
    with ZipFile(BytesIO(await response.body())) as archive:
        xml = ElementTree.fromstring(archive.read("word/document.xml"))
        text = "".join(xml.itertext())
        assert "Деловые новости" in text and "МСК" in text
        rels = ElementTree.fromstring(archive.read("word/_rels/document.xml.rels"))
        urls = [link.attrib["Target"] for link in rels if link.attrib["Type"].endswith("/hyperlink")]
        assert urls and len(urls) == len(set(urls))
        for url in urls:
            parsed = urlsplit(url)
            assert parsed.scheme == "https" and parsed.hostname in {"www.vedomosti.ru", "www.rbc.ru", "www.cbr.ru"}
        return set(urls)


async def refresh_in_desktop(
    page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str,
) -> str:
    app = await open_native_chat(origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(100):
            while not await app.driver.execute(FIND + """
                const button = find(document,'button[data-action="resume-session"]:enabled');
                if (!button) return false;
                button.click();
                return true;
            """):
                await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                if (find(document,'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                const refresh = find(document,'button[data-action="refresh_news"]:enabled');
                if (!refresh) return false;
                refresh.click();
                return true;
            """, [context]):
                await asyncio.sleep(.25)
            while True:
                result = await app.driver.execute(FIND + """
                    const tasks = find(document,'.task-feed')?.querySelectorAll('article.task');
                    if (tasks?.length !== 2) return null;
                    const last = tasks[1];
                    if (!last.querySelector('[data-action="refresh_news"]') || !last.textContent.includes('3 из 3')) return null;
                    if (last.textContent.includes("Выпуск не создан")) return "";
                    return last.querySelector('a.fu-file')?.dataset.fileId;
                """)
                if isinstance(result, str):
                    return result
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "digest-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_market_digest(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("digest", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "market_digest", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await flows_chat_send_message(page, "Все заголовки")
        last = page.locator(".task-feed article.task").last
        await expect(last.locator('[data-action="refresh_news"]')).to_be_visible(timeout=60_000)
        await expect(last).to_contain_text("3 из 3")
        fid = await last.locator("a.fu-file").get_attribute("data-file-id", timeout=8_000)
        assert fid
        links = await links_from_word(page, flows_ui.origin, fid)
        cards = last.locator('a.fu-link')
        await expect(cards).to_have_count(min(3, len(links)))
        for card in await cards.all():
            link = await card.get_attribute("href")
            assert link in links
        _ = await page.screenshot(path=tmp_path / "digest-web.png")
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        refreshed_file_id = await refresh_in_desktop(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context)
        if refreshed_file_id:
            assert refreshed_file_id != fid
            assert links.isdisjoint(await links_from_word(page, flows_ui.origin, refreshed_file_id))
    finally:
        _ = await page.screenshot(path=tmp_path / "digest-state.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
