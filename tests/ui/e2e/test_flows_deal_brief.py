"""S07. Одноимённые сделки, перенос встречи и обновление справки из Desktop."""

import asyncio
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from playwright.async_api import Page, expect

from core.types import parse_json_object
from tests.ui.desktop.native_chat import FIND, open_native_chat
from tests.ui.e2e.networkle_activity_tasks_helpers import NETWORKLE_API_PREFIX, networkle_api_ensure_namespace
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


async def refresh_deal(page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str) -> str:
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
                const update = last?.querySelector('button[data-action="refresh_brief"]:enabled');
                if (!update) return false;
                update.click();
                return true;
            """, [context]):
                await asyncio.sleep(.25)
            while True:
                result = await app.driver.execute(FIND + """
                    const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                    if (!last?.textContent.includes('Подтвердили пилот')) return null;
                    return last.querySelector('a.fu-file')?.dataset.fileId;
                """)
                if isinstance(result, str) and result:
                    return result
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "deal-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_deal_brief(
    flows_ui: AppUI, frontend_ui: AppUI, networkle_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("brief", unique_id)
    space = f"sales_{unique_id}"
    await networkle_api_ensure_namespace(networkle_ui.origin, auth_token_system, namespace=space)
    entities = networkle_ui.origin + NETWORKLE_API_PREFIX + "/entities"

    async def create(description: str) -> str:
        result = await page.request.post(entities, data={
            "name": "Север", "description": description, "entity_type": "deal", "namespace": space,
            "attributes": {"stage": "negotiation"},
        })
        assert result.ok, (result.status, (await result.text())[:180])
        entity_id = parse_json_object(await result.body())["entity_id"]
        assert isinstance(entity_id, str)
        return entity_id

    async def document(fid: str) -> str:
        result = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{fid}")
        assert result.ok, result.status
        with ZipFile(BytesIO(await result.body())) as archive:
            return "".join(ElementTree.fromstring(archive.read("word/document.xml")).itertext())

    first = await create("Обещали смету.\nВозражение — сроки запуска.")
    other = await create("Уточнить доставку на склад.")
    assert first != other
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "deal_brief", "name": flow_id},
    )
    assert installed.ok, installed.status
    last = page.locator(".task-feed article.task").last

    async def prepare(deal: str, when: str, fact: str) -> str:
        await flows_chat_send_message(page, f"{networkle_ui.origin}/networkle/entities/{deal}\n{when}")
        await expect(last).to_contain_text(fact, timeout=20_000)
        await expect(last).to_contain_text(when)
        await expect(last.locator("a.fu-link")).to_have_attribute("href", f"/networkle/entities/{deal}")
        fid = await last.locator("a.fu-file").get_attribute("data-file-id")
        assert fid
        return fid

    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        a = await prepare(first, "18.12.2026 10:00", "Обещали смету")
        b = await prepare(other, "18.12.2026 12:00", "на склад")
        moved = await prepare(first, "19.12.2026 11:30", "Обещали смету")
        assert len({a, b, moved}) == 3
        before = await document(b)
        assert "на склад" in before and first not in before
        result = await page.request.put(f"{entities}/{first}", data={"description": "Подтвердили пилот на 20 мест."})
        assert result.ok, result.status
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        fid = await refresh_deal(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context)
        after = await document(fid)
        assert "Подтвердили пилот" in after and "19.12.2026 11:30" in after
        assert first in after and other not in after and "на склад" not in after
        assert "Обещали смету" in await document(a)
        assert before == await document(b)
    finally:
        _ = await page.screenshot(path=tmp_path / "deal-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
        for eid in (first, other):
            _ = await page.request.delete(f"{entities}/{eid}")
