"""S14. Два реальных расчёта сверки на одном наборе платежей."""

import asyncio
from io import BytesIO
from pathlib import Path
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
    pytest.mark.timeout(180),
]


async def repeat_benchmark(page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str) -> str:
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
                if (find(document,'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                const update = last?.querySelector('button[data-action="remeasure"]:enabled');
                if (!update) return false;
                update.click();
                return true;
            """, [context]):
                await asyncio.sleep(.25)
            while True:
                result = await app.driver.execute(FIND + """
                    const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                    if (find(document,'.task-feed').querySelectorAll('article.task').length !== 3
                            || !last?.querySelector('.fu-alert')?.textContent.includes('Все суммы совпали')) return null;
                    return last.querySelector('a.fu-file')?.dataset.fileId;
                """)
                if isinstance(result, str) and result:
                    return result
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "benchmark-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_reconciliation_benchmark(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("measure", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "reconciliation_benchmark", "name": flow_id},
    )
    assert installed.ok, installed.status

    async def check_series(fid: str) -> str:
        result = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{fid}")
        assert result.ok, result.status
        with ZipFile(BytesIO(await result.body())) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
            text = "".join(root.itertext())
            assert all(key in text for key in ("def scan(", "def indexed(", "Счетов · 120", "Платежей · 240"))
            rows = root.findall(".//{*}tr")
            assert len(rows) == 8
            for number, row in enumerate(rows[1:], 1):
                index, before, after = [int("".join(cell.itertext())) for cell in row.findall("{*}tc")]
                assert index == number and before > 0 and after > 0
            digest = text.split("SHA-256 входа · ")[1][:64]
            assert len(bytes.fromhex(digest)) == 32
            return digest

    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        last = page.locator(".task-feed article.task").last
        await flows_chat_send_message(page, "A1;100")
        await expect(last).to_contain_text("Ускорение не подтверждено", timeout=22_000)
        await flows_chat_send_message(page, "\n".join(f"INV{i % 120:03};{200 + i}" for i in range(240)))
        await expect(last).to_contain_text("Платежей · 240", timeout=25_000)
        first = await last.locator("a.fu-file").get_attribute("data-file-id")
        assert first
        digest = await check_series(first)
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        second = await repeat_benchmark(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context)
        assert first != second
        assert await check_series(second) == digest
    finally:
        _ = await page.screenshot(path=tmp_path / "benchmark-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
