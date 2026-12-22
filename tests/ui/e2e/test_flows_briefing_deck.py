"""S10. Три редактируемых слайда из одной таблицы. Переиздание меняет только диаграмму."""

import asyncio
import re
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from playwright.async_api import Page, expect
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE
from pptx.shapes.autoshape import Shape
from pptx.shapes.graphfrm import GraphicFrame

from tests.ui.desktop.native_chat import FIND, open_native_chat, send_native_message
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
    pytest.mark.timeout(220),
]

TITLE = "Результаты продаж по регионам за первый квартал с учётом возвратов и корректировок, тыс. рублей"
DATA = TITLE + "\nЦентр;320;NetWorkle за март, строка 5\nУрал;180,50;NetWorkle за март, строка 6"


async def read_deck(page: Page, flows: AppUI, file_id: str, *, bars: bool) -> bytes:
    response = await page.request.get(f"{flows.origin}/flows/api/v1/files/download/{file_id}")
    assert response.ok, response.status
    raw = await response.body()
    slides = Presentation(BytesIO(raw)).slides
    assert len(slides) == 3
    text = [[shape.text for shape in slide.shapes if isinstance(shape, Shape)] for slide in slides]
    assert TITLE in text[0] and "500,50" in text[0]
    assert "NetWorkle за март, строка 5" in text[2] and "NetWorkle за март, строка 6" in text[2]
    chart, = [s.chart for s in slides[1].shapes if isinstance(s, GraphicFrame) and s.has_chart]
    assert chart.chart_type == (XL_CHART_TYPE.COLUMN_CLUSTERED if bars else XL_CHART_TYPE.PIE)
    with ZipFile(BytesIO(raw)) as archive:
        root = ElementTree.fromstring(archive.read("ppt/charts/chart1.xml"))
        assert [float(v.text or "") for v in root.findall(".//{*}ser/{*}val//{*}pt/{*}v")] == [320, 180.5]
        assert [v.text for v in root.findall(".//{*}ser/{*}cat//{*}pt/{*}v")] == ["Центр", "Урал"]
    return raw


async def verify_deck(page: Page, flows: AppUI, flow_id: str, tmp_path: Path) -> None:
    await flows_open_chat_page(page, flows, flow_id)
    await flows_chat_wait_ready(page)
    cards = page.locator("a.fu-file").filter(has_text=".pptx")
    try:
        await flows_chat_send_message(page, DATA.replace("180,50", "-1"))
        await expect(page.get_by_text("Укажите неотрицательное число", exact=False)).to_be_visible(timeout=25_000)
        await flows_chat_send_message(page, DATA)
        create = page.locator('[data-action="create_deck"]')
        await expect(create).to_be_visible(timeout=20_000)
        plan = page.locator(".assistant-response").filter(has_text="Доли на круговой диаграмме")
        await expect(plan).to_be_visible()
        plan_box = await plan.bounding_box()
        button_box = await create.bounding_box()
        assert plan_box and button_box and button_box["y"] >= plan_box["y"] + plan_box["height"]
        _ = await page.screenshot(path=tmp_path / "slides-plan.png")
        await expect(cards).to_have_count(0)
        await create.click()
        await expect(cards).to_have_count(1, timeout=35_000)
        original = await cards.first.get_attribute("data-file-id")
        assert original
        first = await read_deck(page, flows, original, bars=False)
        await page.locator('[data-action="show_bars"]').click()
        await expect(cards).to_have_count(2, timeout=35_000)
        changed = await cards.last.get_attribute("data-file-id")
        assert changed and changed != original
        second = await read_deck(page, flows, changed, bars=True)
        assert await read_deck(page, flows, original, bars=False) == first
        with ZipFile(BytesIO(first)) as before, ZipFile(BytesIO(second)) as after:
            for pos in (1, 3):
                part = f"ppt/slides/slide{pos}.xml"
                assert before.read(part) == after.read(part)
        await cards.last.click()
        await page.bring_to_front()
        viewer = page.locator(".workspace-document")
        frame = viewer.frame_locator('iframe[name="frameEditor"]')
        await expect(frame.locator("#id_viewer")).to_be_visible(timeout=90_000)
        await expect(frame.locator(".loadmask:visible, .asc-loadmask:visible")).to_have_count(0, timeout=30_000)
        await expect(viewer.locator(".editor-loading-overlay")).to_have_count(0, timeout=30_000)
        _ = await page.screenshot(path=tmp_path / "slides-cover.png")
        await frame.locator("#id_thumbnails").click(position={"x": 70, "y": 56})
        await page.keyboard.press("PageDown")
        await expect(frame.locator("body")).to_contain_text(re.compile(r"2\s+(?:из|of)\s+3"), timeout=15_000)
    finally:
        _ = await page.screenshot(path=tmp_path / "slides-web.png")


async def native_deck(page: Page, home: AppUI, flows: AppUI, flow_id: str, tmp_path: Path, port: int) -> None:
    app = await open_native_chat(home.origin, page, flow_id, tmp_path, port)
    try:
        await send_native_message(app, DATA)
        async with asyncio.timeout(65):
            while not await app.driver.execute(FIND + """
                const create = find(document, 'button[data-action="create_deck"]:enabled');
                if (!create) return false;
                create.click();
                return true;
            """):
                await asyncio.sleep(.25)
            while True:
                file_id = await app.driver.execute(FIND + """
                    const slide = find(document, 'a.fu-file[data-file-id]');
                    if (!slide?.textContent.includes('.pptx')) return null;
                    slide.click();
                    return slide.dataset.fileId;
                """)
                if isinstance(file_id, str) and file_id:
                    break
                await asyncio.sleep(.25)
        _ = await read_deck(page, flows, file_id, bars=False)
        async with asyncio.timeout(90):
            while not await app.driver.execute(FIND + """
                const host = find(document, 'platform-document-viewer-host');
                const frame = host && find(host.shadowRoot, 'iframe.office-frame[data-ready]');
                return host?.fileId === arguments[0] && frame?.clientHeight > 120;
            """, [file_id]):
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "slides-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("native_window_slot", "sandbox_services", "taskiq_worker", "office_service")
@pytest.mark.parametrize("client", ["web", "desktop"])
async def test_briefing_deck(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str,
    tmp_path: Path, client: str, unused_tcp_port: int,
) -> None:
    flow_id = flows_doc_flow_id("deck", unique_id)
    installed = await ui_page_system.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "briefing_deck", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        if client == "web":
            await verify_deck(ui_page_system, flows_ui, flow_id, tmp_path)
        else:
            await native_deck(ui_page_system, frontend_ui, flows_ui, flow_id, tmp_path, unused_tcp_port)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
