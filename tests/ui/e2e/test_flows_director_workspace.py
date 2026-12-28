"""Запуск установленного отчёта в чате и работа с его настоящими файлами."""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from httpx2 import AsyncClient
from openpyxl import Workbook
from PIL import Image, ImageChops
from playwright.async_api import FrameLocator, Page, expect

from apps.flows.di import FlowsDi
from core.types import parse_json_object
from tests.ui.desktop.native_chat import FIND, open_native_chat, send_native_message
from tests.ui.e2e.director_automation import prepare_review, report_code, verify_scheduled_report
from tests.ui.e2e.director_mail import verify_director_mail
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.e2e.ui_gallery import VIEWPORTS, capture_dialog
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(240),
]

SALES = "дата;заказы;выручка\n" + "\n".join(
    f"2026-01-{day:02};{orders};{orders * (1000 if day <= 7 else 1200)}"
    for day, orders in enumerate([10, 20, 15, 15, 20, 10, 10, 20, 10, 10, 10, 10, 10, 10], 1)
)


@pytest.fixture
async def director_flow(
    flows_ui: AppUI,
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    auth_token_system: str,
    unique_id: str,
    office_service: str,
    sandbox_services: dict[str, str],
    taskiq_worker: object,
) -> AsyncIterator[str]:
    _ = office_service, sandbox_services, taskiq_worker
    flow_id = flows_doc_flow_id("director", unique_id)
    installed = await flows_client_http.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        headers=auth_headers_system,
        json={"bundle_id": "director_report", "name": flow_id},
    )
    assert installed.status_code == 200, installed.text
    try:
        yield flow_id
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


async def _ready_editor(page: Page, extension: str) -> FrameLocator:
    await page.bring_to_front()
    pane = page.locator(".workspace-document")
    frame = pane.frame_locator('iframe[name="frameEditor"]')
    surface = "#ws-canvas" if extension == ".xlsx" else "#id_viewer"
    await expect(frame.locator(surface)).to_be_visible(timeout=45_000)
    await expect(frame.locator(".loadmask:visible, .asc-loadmask:visible")).to_have_count(
        0, timeout=30_000
    )
    # The canvas can mount before OnlyOffice sends onDocumentReady to the host.
    await expect(pane.locator(".editor-loading-overlay")).to_have_count(0, timeout=30_000)
    return frame


async def _focus_editor(frame: FrameLocator, extension: str) -> None:
    await frame.locator("#editor_sdk").click(position={"x": 180, "y": 180})
    if extension == ".docx":
        await expect(frame.locator("textarea:focus, [contenteditable=true]:focus")).to_have_count(1)


async def _edit_office_file(
    page: Page, origin: str, file_id: str, extension: str, original: bytes, tmp_path: Path
) -> None:
    """Real keyboard edits followed by an independent read from Files."""
    pane = page.locator(".workspace-document")
    frame = await _ready_editor(page, extension)
    if extension == ".docx":
        layout = pane.locator(".document-layout")
        zoom = frame.locator("#label-zoom")
        horizontal = frame.locator("#id_horscrollpanel")
        await expect(horizontal).to_be_hidden()
        await expect(zoom).to_have_text(re.compile(r".*\d+%"))
        split = await zoom.text_content()
        assert split
        _ = await page.screenshot(path=tmp_path / "word-split.png")
        await layout.click()
        await expect(pane).to_have_attribute("data-cover", "")
        await expect(zoom).not_to_have_text(split)
        await expect(horizontal).to_be_hidden()
        expanded = await zoom.text_content()
        assert expanded
        split_value = re.search(r"(\d+)%", split)
        wide_value = re.search(r"(\d+)%", expanded)
        assert wide_value and split_value
        assert int(wide_value[1]) > int(split_value[1])
        _ = await page.screenshot(path=tmp_path / "word-wide.png")
        await layout.click()
        await expect(zoom).to_have_text(split)
        await expect(horizontal).to_be_hidden()
    await _focus_editor(frame, extension)
    await page.keyboard.press("Control+Home", delay=120)
    marker = "ApprovedByDirector"
    await page.keyboard.type(marker, delay=35)
    await page.keyboard.press("Enter")
    await expect(pane.locator(".document-save-close")).to_be_visible(timeout=10_000)
    _ = await page.screenshot(path=tmp_path / f"edit{extension}.png")
    data = await _save_checkpoint(page, origin, file_id)
    assert data != original
    with ZipFile(BytesIO(data)) as archive:
        member = "xl/sharedStrings.xml" if extension == ".xlsx" else "word/document.xml"
        assert marker.encode() in archive.read(member)
        if extension == ".xlsx":
            _check_sales_totals(ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml")))


def _same_viewport(first: bytes, second: bytes) -> bool:
    """Ignore the blinking caret and PNG metadata when checking for a completed repaint."""
    with Image.open(BytesIO(first)) as before, Image.open(BytesIO(second)) as after:
        if before.size != after.size:
            return False
        diff = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).convert("L")
        return diff.histogram()[0] >= before.width * before.height * 0.999


def _check_sales_totals(sheet: ElementTree.Element) -> None:
    """Убеждаемся, что OnlyOffice пересчитал формулы и сохранил результаты."""
    for address, expected in (
        ("B18", "-0.2"), ("C18", "-0.04"), ("D18", "0.2"),
        ("B21", "-20000"), ("C21", "16000"), ("D21", "-4000"),
    ):
        cell = sheet.find(f".//{{*}}c[@r='{address}']")
        assert cell is not None and cell.find("{*}f") is not None, address
        value = cell.findtext("{*}v")
        assert value, address
        assert Decimal(value).quantize(Decimal("0.0001")) == Decimal(expected), (address, value)


@pytest.mark.parametrize("source", ["paste", "csv", "xlsx"])
async def test_director_report(
    flows_ui: AppUI, ui_page_system: Page, director_flow: str, source: str, tmp_path: Path
) -> None:
    page = ui_page_system
    try:
        await flows_open_chat_page(page, flows_ui, director_flow)
        await flows_chat_wait_ready(page)
        if source != "paste":
            path = tmp_path / f"{director_flow}.{source}"
            if source == "xlsx":
                book = Workbook()
                sheet = book.active
                assert sheet is not None
                sheet.append(["дата", "заказы", "выручка"])
                for line in SALES.splitlines()[1:]:
                    day, orders, revenue = line.split(";")
                    sheet.append([date.fromisoformat(day), int(orders), int(revenue)])
                book.save(path)
            else:
                _ = path.write_text(SALES, encoding="utf-8-sig")
            await page.locator("flow-ui-conversation input[type=file]").set_input_files(path)
        await flows_chat_send_message(page, SALES if source == "paste" else "Сравни продажи")
        cards = page.locator("a.fu-file").filter(has_text="2026-01-14-")
        await expect(cards).to_have_count(3, timeout=45_000)
        for fragment in ("-4%", "-20%", "20%", "-20 000", "16 000"):
            await expect(page.get_by_text(fragment).first).to_be_visible()
        chart = page.locator("figure.fu-chart")
        await expect(chart.locator("svg polyline")).to_have_count(2)
        await expect(chart.locator("svg circle")).to_have_count(14)
        assert await chart.evaluate("""figure => {
            const lines = [...figure.querySelectorAll('polyline')];
            const markers = [...figure.querySelectorAll('.legend path')];
            return lines.length === markers.length && lines.every((line, i) =>
                getComputedStyle(line).stroke === getComputedStyle(markers[i]).stroke);
        }""")
        await chart.locator("summary").click()
        await expect(chart.locator("tbody tr")).to_have_count(7)
        await expect(chart.locator("th")).to_have_text(["День", "Первая неделя", "Вторая неделя"])
        _ = await page.screenshot(path=tmp_path / "chart-table.png", animations="disabled")
        if source == "xlsx":
            await page.set_viewport_size({"width": 320, "height": 700})
            table = chart.locator(".fu-table-wrap")
            await table.scroll_into_view_if_needed()
            assert await table.evaluate("el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight")
            assert await chart.locator("th").first.evaluate(
                "el => { const r = document.createRange(); r.selectNodeContents(el); return r.getClientRects().length === 1 }"
            )
            _ = await page.screenshot(path=tmp_path / "chart-table-mobile.png", animations="disabled")
            await page.set_viewport_size(VIEWPORTS["desktop"])
        await chart.locator("summary").click()
        await cards.filter(has_text=".viz").click()
        pane = page.locator(".workspace-document")
        await expect(pane.locator("canvas")).to_be_visible(timeout=20_000)
        await expect(pane.get_by_text("Скачать PNG", exact=True)).to_be_visible()
        active = page.locator('a.fu-file[aria-current="true"]')
        await expect(active).to_have_count(1)
        await expect(active).to_contain_text(".viz")
        await capture_dialog(page, "flows", f"director_document_{source}", "desktop")
        _ = await page.screenshot(path=tmp_path / "chart.png")
        await page.set_viewport_size(VIEWPORTS["mobile"])
        await expect(pane).to_have_attribute("data-cover", "")
        await capture_dialog(page, "flows", f"director_document_{source}", "mobile")
        _ = await page.screenshot(path=tmp_path / "narrow.png")
        await pane.locator(".document-close").click()
        await expect(pane).to_have_count(0)
        await expect(cards.first).to_be_visible()
        await expect(active).to_have_count(0)
        if source != "paste":
            return
        await page.set_viewport_size(VIEWPORTS["desktop"])
        for extension in (".xlsx", ".docx"):
            link = cards.filter(has_text=extension)
            file_id = await link.get_attribute("data-file-id")
            assert file_id
            download = await page.request.get(
                f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}"
            )
            assert download.ok, download.status
            original = await download.body()
            with ZipFile(BytesIO(original)) as archive:
                if extension == ".xlsx":
                    sheet = archive.read("xl/worksheets/sheet1.xml")
                    assert b"SUM(B2:B8)" in sheet and b"SUM(C9:C15)" in sheet
                else:
                    assert b"-4%" in archive.read("word/document.xml")
                    assert b'w:val="ru-RU"' in archive.read("word/styles.xml")
            await link.click()
            await _edit_office_file(page, flows_ui.origin, file_id, extension, original, tmp_path)
    finally:
        _ = await page.screenshot(path=tmp_path / "chat.png")


@pytest.mark.sandbox_vm
async def test_empty_canvas(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, tmp_path: Path
) -> None:
    page = ui_page_system
    _ = await page.goto(f"{flows_ui.origin}/flows/", wait_until="domcontentloaded")
    await page.locator('flows-catalog-list [data-action="create-flow"]').first.click()
    await expect(page.locator('platform-picker-card[value="director_report"]')).to_be_visible(
        timeout=15_000
    )
    _ = await page.screenshot(path=tmp_path / "catalog.png")
    await page.locator('[data-action="blank-canvas"]').click()
    canvas = page.locator("flows-flow-canvas svg.canvas-host")
    await expect(canvas).to_be_visible(timeout=20_000)
    await expect(canvas.locator("g.node")).to_have_count(0)
    code = page.locator('flows-node-types-sidebar [data-node-type="code"]').first
    await expect(code).to_be_visible(timeout=10_000)
    await capture_dialog(page, "flows", "empty_canvas", "desktop")
    await expect(page.locator('[data-action="create-canvas"] button')).to_be_disabled()
    _ = await page.screenshot(path=tmp_path / "blank.png")
    flow_id = page.url.split("/drafts/")[1].split("/")[0]
    assert flow_id.startswith("canvas_")
    await code.click()
    await page.locator('flows-code-node-drop-modal [value="blank"]').click(timeout=10_000)
    await expect(canvas.locator("g.node")).to_have_count(1)
    _ = await page.reload(wait_until="domcontentloaded")
    await expect(canvas.locator("g.node")).to_have_count(1, timeout=15_000)
    try:
        create = page.locator('[data-action="create-canvas"] button')
        await expect(create).to_be_disabled()
        name = page.locator("platform-field.toolbar-context input")
        await name.fill(flow_id)
        await name.blur()
        await expect(create).to_be_enabled()
        await create.click()
        # Creation publishes a code node before routing to the persisted graph.
        await expect(page).to_have_url(f"{flows_ui.origin}/flows/{flow_id}/editor", timeout=45_000)
        _ = await page.reload(wait_until="domcontentloaded")
        await expect(canvas.locator("g.node")).to_have_count(1, timeout=15_000)
    finally:
        _ = await page.screenshot(path=tmp_path / "created.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.timeout(360)
@pytest.mark.usefixtures("native_window_slot")
@pytest.mark.parametrize("resume_web", [False, True], ids=["desktop", "web-desktop-web"])
async def test_native_director_report(
    frontend_ui: AppUI,
    flows_ui: AppUI,
    resume_web: bool,
    unused_tcp_port: int,
    ui_page_system: Page,
    ui_page_system_member: Page,
    director_flow: str,
    tmp_path: Path,
) -> None:
    """Логин настоящего Rust-клиента и запуск шаблона в нативном окне."""
    page = ui_page_system
    context_id = first_file = first_task = edited_id = ""
    if resume_web:
        await flows_open_chat_page(page, flows_ui, director_flow)
        await flows_chat_wait_ready(page)
        await flows_chat_send_message(page, SALES)
        first = page.locator("a.fu-file").filter(has_text=".viz")
        await expect(first).to_be_visible(timeout=60_000)
        first_file = await first.get_attribute("data-file-id")
        first_task = await page.locator("article.task[data-task-id]").get_attribute("data-task-id")
        context_id = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context_id and first_task and first_file
        document = page.locator("a.fu-file").filter(has_text=".docx")
        edited_id = await document.get_attribute("data-file-id")
        assert edited_id
        original = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{edited_id}")
        assert original.ok
        await document.click()
        await _edit_office_file(
            page, flows_ui.origin, edited_id, ".docx", await original.body(), tmp_path
        )
        _ = await page.goto("about:blank")
    app = await open_native_chat(frontend_ui.origin, page, director_flow, tmp_path, unused_tcp_port)
    find = FIND

    async def until(script: str, *, timeout: int = 75) -> None:
        async with asyncio.timeout(timeout):
            while not await app.driver.execute(
                script, [context_id, first_file, first_task, edited_id]
            ):
                await asyncio.sleep(0.25)

    async def settled_screenshot() -> bytes:
        # WebKit may expose the canvas before the series or editor finishes painting.
        async with asyncio.timeout(10):
            shot = await app.driver.screenshot()
            while True:
                await asyncio.sleep(0.25)
                current = await app.driver.screenshot()
                if _same_viewport(current, shot):
                    return current
                shot = current

    async def check_native_layout(extension: str) -> None:
        # Inspect the host's viewport only. DocumentServer runs on another origin.
        measure = find + """
            const frame = find(document, 'iframe.office-frame[data-ready]');
            return frame?.getBoundingClientRect().width;
        """
        if extension == "docx":
            file_id = await app.driver.execute(find + """
                return find(document, 'platform-document-viewer-host').fileId;
            """)
            assert isinstance(file_id, str) and file_id
            response = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}")
            assert response.ok
            with ZipFile(BytesIO(await response.body())) as archive:
                assert b'w:val="ru-RU"' in archive.read("word/styles.xml")
        previous = await app.driver.execute(measure)
        assert isinstance(previous, (int, float)) and previous > 0
        for mode in ("expanded", "restored"):
            await until(find + """
                const button = find(document, '.document-layout');
                if (!button) return false;
                button.click();
                return true;
            """)
            async with asyncio.timeout(10):
                while True:
                    width = await app.driver.execute(measure)
                    assert isinstance(width, (int, float))
                    if (width > previous if mode == "expanded" else width == previous):
                        break
                    await asyncio.sleep(0.1)
            shot = await settled_screenshot()
            _ = (tmp_path / f"desktop-{extension}-{mode}.png").write_bytes(shot)

    async def save_native_document(extension: str) -> None:
        """Use native input for the cross-origin editor. The parent page only handles the viewer controls."""
        await app.focus_window()
        box = await app.driver.execute(find + """
            const frame = find(document, 'iframe.office-frame[data-ready]');
            const host = find(document, 'platform-document-viewer-host');
            const {left, top, width} = frame.getBoundingClientRect();
            return [left, top, width, host.fileId];
        """)
        assert isinstance(box, list) and len(box) == 4
        left, top, width, file_id = box
        assert isinstance(left, (int, float)) and isinstance(top, (int, float))
        assert isinstance(width, (int, float)) and isinstance(file_id, str)
        focus_check = find + """
            const frame = find(document, 'iframe.office-frame[data-ready]');
            return frame && frame.getRootNode().activeElement === frame;
        """
        if extension == "docx":
            assert file_id == edited_id
            # Click to the right of the first paragraph to preserve the Web edit.
            app.click_content(left + width * 0.68, top + 156)
        else:
            # A1 is initially selected even when the toolbar still owns the keyboard.
            # Select B1 first, then return to the date heading without editing B1.
            app.click_content(left + 220, top + 84)
            await until(focus_check, timeout=10)
            app.click_content(left + 118, top + 84)
        await until(focus_check, timeout=10)
        # Return commits a spreadsheet cell or starts a Word paragraph.
        for char in ("\rdesk" if extension == "docx" else "desk\r"):
            app.press_key(char)
            await asyncio.sleep(0.08)
        await until(find + "return !!find(document, '.document-save-close');", timeout=15)
        _ = (tmp_path / f"typed-{extension}.png").write_bytes(await app.driver.screenshot())
        await until(find + """
            find(document, '.document-save-close').click();
            return true;
        """)
        await until(find + "return !find(document, '.workspace-document');")
        stored = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}")
        assert stored.ok, stored.status
        data = await stored.body()
        with ZipFile(BytesIO(data)) as archive:
            if extension == "xlsx":
                sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
                strings = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
                index = sheet.findtext(".//{*}c[@r='A1']/{*}v")
                assert index is not None and strings[int(index)].findtext("{*}t") == "desk"
                assert sheet.findtext(".//{*}c[@r='B16']/{*}f") == "SUM(B2:B8)"
                assert sheet.findtext(".//{*}c[@r='C17']/{*}f") == "SUM(C9:C15)"
                _check_sales_totals(sheet)
            else:
                xml = archive.read("word/document.xml")
                assert b"desk" in xml and b"ApprovedByDirector" in xml

    try:
        if resume_web:
            await until(find + """
                const panel = find(document, 'flow-ui-workspace')?.shadowRoot;
                if (!panel) return false;
                const resume = panel.querySelector('button[data-action="resume-session"]');
                return resume?.textContent.includes('2026-01-01');
            """)
            _ = (tmp_path / "continue.png").write_bytes(await app.driver.screenshot())
            await until(find + """
                find(document, 'button[data-action="resume-session"]').click();
                return true;
            """)
            await until(find + """
                const chat = find(document, 'platform-flow-ui');
                if (chat?.getAttribute('context-id') !== arguments[0]) return false;
                const task = find(chat.shadowRoot, 'article.task[data-task-id]');
                return task?.dataset.taskId === arguments[2] &&
                    find(task, 'a.fu-file')?.dataset.fileId === arguments[1];
            """)
            member = ui_page_system_member
            await flows_open_chat_page(member, flows_ui, director_flow)
            await flows_chat_wait_ready(member)
            await _open_shared_document(member, edited_id)
            await _write_paragraph(member, "WebReview", "End")
            await app.focus_window()
            await until(find + """
                const card = find(document, 'a.fu-file[data-file-id="' + arguments[3] + '"]');
                if (!card) return false;
                card.click();
                return true;
            """)
            await until(find + """
                const host = find(document, 'platform-document-viewer-host');
                return host?.fileId === arguments[3] &&
                    Boolean(find(host.shadowRoot, 'iframe.office-frame[data-ready]'));
            """, timeout=135)
            _ = (tmp_path / "resumed-docx.png").write_bytes(await app.driver.screenshot())
            await save_native_document("docx")
            await _write_paragraph(member, "WebContinued", "End")
            _ = await member.screenshot(path=tmp_path / "web-after-desktop.png")
            combined = _document_text(await _save_checkpoint(member, flows_ui.origin, edited_id))
            for marker in ("ApprovedByDirector", "desk", "WebReview", "WebContinued"):
                assert marker in combined, marker
        await send_native_message(app, SALES.replace("2026-01", "2026-02") if resume_web else SALES)
        await until(
            find
            + """
            const link = find(document, arguments[0]
                ? 'article.task:last-of-type a.fu-file' : 'a.fu-file');
            if (arguments[0] && !link?.textContent.includes('2026-02-14')) return false;
            if (!link || !link.textContent.includes('.viz')) return false;
            link.click();
            return true;
        """
        )
        await until(
            find
            + """
            const host = find(document, 'platform-echarts-host');
            const canvas = host && find(host.shadowRoot, 'canvas');
            return Boolean(canvas && canvas.offsetWidth > 0 && canvas.offsetHeight > 0);
        """
        )
        if not resume_web:
            _ = (tmp_path / "chart.png").write_bytes(await settled_screenshot())
            for extension in ("docx", "xlsx"):
                await until(find + """
                    const close = find(document, '.document-close');
                    if (!close) return false;
                    close.click();
                    return true;
                """)
                await until(find + """
                    if (find(document, '.workspace-document')) return false;
                    const files = find(document, 'flow-ui-files-panel');
                    const trigger = files?.shadowRoot.querySelector('button.trigger');
                    if (!trigger) return false;
                    trigger.click();
                    return true;
                """)
                await until(find + f"""
                    const row = find(document, 'button.file-row[title$=".{extension}"]');
                    if (!row) return false;
                    row.click();
                    return true;
                """)
                await until(find + """
                    const frame = find(document, 'iframe.office-frame[data-ready]');
                    return Boolean(frame && frame.offsetWidth > 0 && frame.offsetHeight > 0);
                """, timeout=135)
                _ = (tmp_path / f"desktop-{extension}.png").write_bytes(await app.driver.screenshot())
                await check_native_layout(extension)
            await save_native_document("xlsx")
        if resume_web:
            second_file = await app.driver.execute(
                find + "return find(document, 'article.task:last-of-type a.fu-file').dataset.fileId;"
            )
            assert isinstance(second_file, str) and second_file != first_file
            await flows_open_chat_page(page, flows_ui, director_flow)
            await flows_chat_wait_ready(page)
            panel = page.locator("flow-ui-workspace")
            toggle = panel.locator("button.toggle")
            if await toggle.get_attribute("aria-expanded") == "false":
                await toggle.click()
            await panel.locator("button.session").filter(has_text="2026-01-01").click(timeout=20_000)
            await expect(page.locator("flows-chat-page platform-flow-ui")).to_have_attribute(
                "context-id", context_id, timeout=20_000
            )
            await expect(page.locator("article.task[data-task-id]")).to_have_count(2, timeout=20_000)
            await expect(page.locator(f'article.task[data-task-id="{first_task}"]')).to_have_count(1)
            await expect(panel.locator("button.resume-session")).to_have_count(0)
            await expect(page.locator("a.fu-file")).to_have_count(6)
            stored = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{edited_id}")
            assert stored.ok
            with ZipFile(BytesIO(await stored.body())) as archive:
                assert b"ApprovedByDirector" in archive.read("word/document.xml")
            for file_id in (first_file, second_file, edited_id):
                await expect(page.locator(f'a.fu-file[data-file-id="{file_id}"]')).to_have_count(1)
            await page.locator(f'a.fu-file[data-file-id="{second_file}"]').click()
            await expect(page.locator(".workspace-document canvas")).to_be_visible(timeout=20_000)
            _ = await page.screenshot(path=tmp_path / "resumed-web.png")
    finally:
        try:
            _ = (tmp_path / "desktop.png").write_bytes(await app.driver.screenshot())
        finally:
            await app.close()


async def test_edit_attachment(
    flows_ui: AppUI, ui_page_system: Page, director_flow: str, tmp_path: Path
) -> None:
    """Открытие из списка файлов, защита от потери правок и повторное чтение."""
    page = ui_page_system
    await flows_open_chat_page(page, flows_ui, director_flow)
    await flows_chat_wait_ready(page)
    notes = tmp_path / f"{director_flow}.md"
    _ = notes.write_text("Проверить отчёт", encoding="utf-8")
    await page.locator("flow-ui-conversation input[type=file]").set_input_files(notes)
    await flows_chat_send_message(page, "Проверь формат")
    await expect(page.locator("article.task[data-task-id]").last).to_contain_text(
        "Выберите один источник продаж. Приложите CSV или XLSX", timeout=20_000,
    )
    panel = page.locator("flow-ui-files-panel")
    pane = page.locator(".workspace-document")
    editor = pane.locator("platform-code-editor .cm-content")
    trigger = panel.locator("button.trigger")
    note = panel.locator("button.file-row").filter(has_text=notes.name)
    await trigger.click()
    await note.click()
    await expect(pane.get_by_text("Проверить отчёт", exact=True)).to_be_visible(timeout=15_000)
    await pane.get_by_role("button", name="Код", exact=True).click()
    await expect(editor).to_contain_text("Проверить отчёт")
    await editor.click()
    await page.keyboard.press("ControlOrMeta+a")
    await page.keyboard.insert_text("Суммы проверены")
    await expect(editor).to_contain_text("Суммы проверены")
    await pane.locator(".document-close").click()
    await expect(pane.locator("[role=alert]")).to_be_visible()
    await capture_dialog(page, "flows", "unsaved_attachment", "desktop")
    save = pane.locator("platform-document-text-viewer .toolbar platform-button")
    await save.click()
    await expect(pane.locator("[role=alert]")).to_have_count(0)
    await pane.locator(".document-close").click()
    await expect(pane).to_have_count(0)
    await trigger.click()
    await note.click()
    await expect(pane.get_by_text("Суммы проверены", exact=True)).to_be_visible(timeout=15_000)


async def test_director_correction(
    flows_ui: AppUI, ui_page_system: Page, director_flow: str
) -> None:
    """После ошибки не создаём выпуск. Исправление с нулевой базой даёт отчёт."""
    page = ui_page_system
    await flows_open_chat_page(page, flows_ui, director_flow)
    await flows_chat_wait_ready(page)
    await flows_chat_send_message(page, SALES.replace("2026-01-08", "2026-01-07"))
    await expect(page.get_by_text("Дата 2026-01-07 повторяется", exact=False)).to_be_visible(
        timeout=20_000
    )
    await expect(page.locator("a.fu-file")).to_have_count(0)
    zero_week = "\n".join(f"2026-01-{day:02};0;0" for day in range(1, 8))
    corrected = "\n".join(["дата;заказы;выручка", zero_week, *SALES.splitlines()[8:]])
    await flows_chat_send_message(page, corrected)
    await expect(page.locator("a.fu-file")).to_have_count(3, timeout=30_000)
    await expect(page.get_by_text("За неделю без заказов", exact=False)).to_be_visible()
    await expect(page.get_by_text("нет базы", exact=False).first).to_be_visible()


async def test_close_parallel_preview(
    flows_ui: AppUI, ui_page_system: Page, director_flow: str, tmp_path: Path
) -> None:
    """Закрытие просмотра в одной вкладке не лишает другую права продолжить ввод."""
    editor = ui_page_system
    await flows_open_chat_page(editor, flows_ui, director_flow)
    await flows_chat_wait_ready(editor)
    await flows_chat_send_message(editor, SALES)
    link = editor.locator("a.fu-file").filter(has_text=".docx")
    await expect(link).to_have_count(1, timeout=45_000)
    file_id = await link.get_attribute("data-file-id")
    assert file_id
    url = f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}"
    original = await editor.request.get(url)
    assert original.ok
    await link.click()
    frame = await _ready_editor(editor, ".docx")

    preview = await editor.context.new_page()
    try:
        await flows_open_chat_page(preview, flows_ui, director_flow)
        await flows_chat_wait_ready(preview)
        panel = preview.locator("flow-ui-workspace")
        toggle = panel.locator("button.toggle")
        if await toggle.get_attribute("aria-expanded") == "false":
            await toggle.click()
        await panel.locator("button.session").filter(has_text="2026-01-01").click(timeout=20_000)
        await preview.locator(f'a.fu-file[data-file-id="{file_id}"]').click(timeout=20_000)
        _ = await _ready_editor(preview, ".docx")
        await editor.bring_to_front()
        await _focus_editor(frame, ".docx")
        await editor.keyboard.press("Control+Home")
        await editor.keyboard.type("BeforePreviewClosed", delay=35)
        await editor.keyboard.press("Enter")
        await expect(editor.locator(".document-save-close")).to_be_visible(timeout=10_000)
        await preview.bring_to_front()
        await preview.locator(".document-close").click()
        await expect(preview.locator(".workspace-document")).to_have_count(0, timeout=30_000)
    finally:
        await preview.close()
    await editor.bring_to_front()
    try:
        await _edit_office_file(editor, flows_ui.origin, file_id, ".docx", await original.body(), tmp_path)
        saved = await editor.request.get(url)
        assert saved.ok
        with ZipFile(BytesIO(await saved.body())) as archive:
            xml = archive.read("word/document.xml")
            assert b"BeforePreviewClosed" in xml and b"ApprovedByDirector" in xml
    finally:
        _ = await editor.screenshot(path=tmp_path / "after-preview.png")


async def _write_paragraph(page: Page, marker: str, position: str) -> None:
    frame = await _ready_editor(page, ".docx")
    await _focus_editor(frame, ".docx")
    await page.keyboard.press(f"Control+{position}", delay=120)
    if position == "End":
        await page.keyboard.press("Enter", delay=120)
        await expect(page.locator(".document-save-close")).to_be_visible(timeout=10_000)
    # Focus moves between two live editors. Insert one complete fragment after
    # the editing surface has focus, before another collaborator can move the caret.
    await expect(frame.locator("textarea:focus, [contenteditable=true]:focus")).to_have_count(1)
    await page.keyboard.insert_text(marker)
    await page.keyboard.press("Enter")
    await expect(page.locator(".document-save-close")).to_be_visible(timeout=10_000)


async def _save_checkpoint(page: Page, origin: str, file_id: str) -> bytes:
    await page.bring_to_front()
    async with page.expect_response(
        lambda response: response.request.method == "POST" and response.url.endswith(f"/files/{file_id}/sync"),
        timeout=60_000,
    ) as pending:
        await page.locator(".document-save-close").click()
    receipt = await pending.value
    assert receipt.ok, receipt.status
    await expect(page.locator(".workspace-document")).to_have_count(0, timeout=15_000)
    response = await page.request.get(f"{origin}/flows/api/v1/files/download/{file_id}")
    assert response.ok, response.status
    data = await response.body()
    result = parse_json_object(await receipt.body(), "office.sync")
    assert result["file_id"] == file_id and result["file_size"] == len(data)
    assert result["checksum"] == hashlib.sha256(data).hexdigest()
    return data


def _document_text(data: bytes) -> str:
    with ZipFile(BytesIO(data)) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
        return "\n".join("".join(t.text or "" for t in p.iterfind(".//{*}t")) for p in root.iterfind(".//{*}p"))


async def _open_shared_document(member: Page, file_id: str, extension: str = ".docx") -> None:
    # Use CORE's public file-open event without sharing the author's personal history.
    async with member.expect_response(
        lambda response: response.request.method == "GET" and response.url.endswith(f"/files/{file_id}/editor-config"),
    ) as pending:
        await member.locator("flows-chat-page platform-flow-ui").evaluate(
            """(chat, detail) => chat.dispatchEvent(new CustomEvent('platform-document-request', {
                bubbles: true, composed: true, cancelable: true, detail
            }))""", {"fileId": file_id, "name": "Итоги" + extension}
        )
    config = await pending.value
    assert config.ok, f"Редактор второго участника вернул HTTP {config.status}"
    _ = await _ready_editor(member, extension)


async def _change_first_day(page: Page, column: int, value: str) -> None:
    frame = await _ready_editor(page, ".xlsx")
    await _focus_editor(frame, ".xlsx")
    await page.keyboard.press("Control+Home", delay=120)
    await page.keyboard.press("ArrowDown", delay=100)
    for _ in range(column - 1):
        await page.keyboard.press("ArrowRight", delay=100)
    await page.keyboard.type(value, delay=55)
    await page.keyboard.press("Enter", delay=120)
    await expect(page.locator(".document-save-close")).to_be_visible(timeout=10_000)


async def test_shared_spreadsheet(
    flows_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page, director_flow: str, tmp_path: Path,
) -> None:
    """Совместная сверка заказов и выручки, затем пересчёт после выхода владельца."""
    owner, member = ui_page_system, ui_page_system_member
    for page in (owner, member):
        await flows_open_chat_page(page, flows_ui, director_flow)
        await flows_chat_wait_ready(page)
    await flows_chat_send_message(owner, SALES)
    card = owner.locator("a.fu-file").filter(has_text=".xlsx")
    await expect(card).to_have_count(1, timeout=60_000)
    file_id = await card.get_attribute("data-file-id")
    assert file_id
    await card.click()
    _ = await _ready_editor(owner, ".xlsx")
    await _open_shared_document(member, file_id, ".xlsx")
    await _change_first_day(member, 3, "11000")
    await _change_first_day(owner, 2, "11")
    first = await _save_checkpoint(owner, flows_ui.origin, file_id)
    await _change_first_day(member, 3, "12000")
    _ = await member.screenshot(path=tmp_path / "coauthor-xlsx.png")
    last = await _save_checkpoint(member, flows_ui.origin, file_id)
    for data, revenue in ((first, 11000), (last, 12000)):
        with ZipFile(BytesIO(data)) as archive:
            xml = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            expected = {"B2": 11, "C2": revenue, "B16": 101, "C16": 90000 + revenue, "B17": 80, "C17": 96000}
            for address, total in expected.items():
                value = xml.findtext(f".//{{*}}c[@r='{address}']/{{*}}v")
                assert value and Decimal(value) == total, (address, value, total)
            assert xml.findtext(".//{*}c[@r='C16']/{*}f") == "SUM(C2:C8)"


async def test_two_authors(
    flows_ui: AppUI,
    ui_page_system: Page,
    ui_page_system_member: Page,
    director_flow: str,
    tmp_path: Path,
) -> None:
    """Два пользователя одной компании, разные чаты и один документ."""
    owner, member = ui_page_system, ui_page_system_member
    for page in (owner, member):
        await flows_open_chat_page(page, flows_ui, director_flow)
        await flows_chat_wait_ready(page)
    await flows_chat_send_message(owner, SALES)
    card = owner.locator("a.fu-file").filter(has_text=".docx")
    await expect(card).to_have_count(1, timeout=45_000)
    file_id = await card.get_attribute("data-file-id")
    assert file_id
    await card.click()
    _ = await _ready_editor(owner, ".docx")
    await _open_shared_document(member, file_id)
    await _write_paragraph(member, "OperationsBefore", "End")
    await _write_paragraph(owner, "OwnerReview", "Home")
    first = _document_text(await _save_checkpoint(owner, flows_ui.origin, file_id))
    assert "OperationsBefore" in first and "OwnerReview" in first, first
    await card.click()
    _ = await _ready_editor(owner, ".docx")
    await _write_paragraph(owner, "OwnerReturned", "Home")
    await _write_paragraph(member, "OperationsAfter", "End")
    _ = await member.screenshot(path=tmp_path / "coauthor.png")
    second = _document_text(await _save_checkpoint(member, flows_ui.origin, file_id))
    assert "OwnerReturned" in second and "OperationsAfter" in second, second
    await _write_paragraph(owner, "OwnerFinal", "End")
    final = _document_text(await _save_checkpoint(owner, flows_ui.origin, file_id))
    for marker in ("OperationsBefore", "OwnerReview", "OwnerReturned", "OperationsAfter", "OwnerFinal"):
        assert marker in final, marker


async def test_scheduled_director_delivery(
    di: FlowsDi, ui_page_system: Page, flows_ui: AppUI, director_flow: str,
    ui_user_system: UiTestUser, scheduler_service: str,
) -> None:
    _ = scheduler_service
    await verify_scheduled_report(di, ui_page_system, flows_ui, director_flow, ui_user_system, SALES)


async def verify_native_delivery(
    frontend_ui: AppUI, page: Page, director_flow: str, tmp_path: Path, port: int,
) -> None:
    """Заново открыть готовый выпуск без повторного запуска и сверить все вложения с Web."""
    report = page.locator("article.task[data-task-id]")
    await expect(report).to_have_count(1)
    run_id = await report.get_attribute("data-task-id")
    assert run_id
    active = page.locator('button.session[aria-current="page"]')
    title = await active.get_attribute("title")
    activity = await active.locator("time").get_attribute("datetime")
    assert activity
    assert title
    links = report.locator("a.fu-file")
    ids: list[str] = []
    for link in await links.all():
        file_id = await link.get_attribute("data-file-id")
        assert file_id
        ids.append(file_id)
    assert len(set(ids)) == len(ids) == 3
    _ = await page.screenshot(path=tmp_path / "delivery-web.png")
    app = await open_native_chat(frontend_ui.origin, page, director_flow, tmp_path, port)
    try:
        async with asyncio.timeout(60):
            while not await app.driver.execute(FIND + """
                const resume = find(document, 'button[data-action="resume-session"]');
                if (!resume) return false;
                resume.click();
                return true;
            """):
                await asyncio.sleep(0.25)
            while not await app.driver.execute(FIND + """
                const chat = find(document, 'platform-flow-ui');
                if (chat?.getAttribute('context-id') !== arguments[0]) return false;
                const active = find(document, 'button.session[aria-current="page"]');
                if (active?.title !== arguments[2] || active.querySelector('time')?.dateTime !== arguments[3]) return false;
                const task = find(chat.shadowRoot, 'article.task[data-task-id]');
                if (task?.dataset.taskId !== arguments[0]) return false;
                return arguments[1].every(id => find(task, 'a.fu-file[data-file-id="' + id + '"]'));
            """, [run_id, ids, title, activity]):
                await asyncio.sleep(0.25)
        _ = (tmp_path / "delivery-desktop.png").write_bytes(await app.driver.screenshot())
    except TimeoutError:
        _ = (tmp_path / "delivery-timeout.png").write_bytes(await app.driver.screenshot())
        raise
    finally:
        await app.close()


@pytest.mark.timeout(360)
@pytest.mark.usefixtures("native_window_slot", "taskiq_scheduler")
async def test_director_delivery_on_clock(
    di: FlowsDi, ui_page_system: Page, flows_ui: AppUI, director_flow: str,
    ui_user_system: UiTestUser, scheduler_service: str,
    frontend_ui: AppUI, tmp_path: Path, unused_tcp_port: int,
) -> None:
    _ = scheduler_service
    await verify_scheduled_report(di, ui_page_system, flows_ui, director_flow, ui_user_system, SALES, automatic=True)
    await verify_native_delivery(frontend_ui, ui_page_system, director_flow, tmp_path, unused_tcp_port)
    await verify_director_mail(ui_page_system, flows_ui, tmp_path, "Продажи за 2026-02-08 — 2026-02-14")


@pytest.mark.usefixtures("native_window_slot")
async def test_native_lara_review(
    di: FlowsDi, ui_page_system: Page, flows_ui: AppUI, director_flow: str,
    ui_user_system: UiTestUser, frontend_ui: AppUI, tmp_path: Path, unused_tcp_port: int,
) -> None:
    """Продолжить диалог Web, проверить отказ и применение правки из нативного окна."""
    page = ui_page_system
    await flows_open_chat_page(page, flows_ui, director_flow)
    await flows_chat_wait_ready(page)
    await flows_chat_send_message(page, SALES)
    await expect(page.locator("a.fu-file")).to_have_count(3, timeout=60_000)
    context_id = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
    assert context_id
    url = f"{flows_ui.origin}/flows/api/v1/flows/{director_flow}"
    original, edited = await prepare_review(di, page, url, director_flow, context_id, ui_user_system)
    app = await open_native_chat(frontend_ui.origin, page, director_flow, tmp_path, unused_tcp_port)
    try:
        async with asyncio.timeout(50):
            while not await app.driver.execute(FIND + """
                const resume = find(document, 'button[data-action="resume-session"]');
                if (!resume) return false;
                resume.click();
                return true;
            """):
                await asyncio.sleep(0.25)
            for index, (choice, expected) in enumerate((("reject", original), ("apply", edited))):
                while not await app.driver.execute(FIND + """
                    const chat = find(document, 'platform-flow-ui');
                    if (chat?.getAttribute('context-id') !== arguments[0]) return false;
                    const button = find(chat.shadowRoot, 'button[data-action="' + arguments[1] + '_pending_action"]:enabled');
                    if (!button) return false;
                    button.scrollIntoView({block: 'center'});
                    return true;
                """, [context_id, choice]):
                    await asyncio.sleep(0.25)
                _ = (tmp_path / f"lara-{choice}.png").write_bytes(await app.driver.screenshot())
                _ = await app.driver.execute(FIND + """
                    const chat = find(document, 'platform-flow-ui');
                    find(chat.shadowRoot, 'button[data-action="' + arguments[0] + '_pending_action"]:enabled').click();
                """, [choice])
                while not await app.driver.execute(FIND + """
                    const chat = find(document, 'platform-flow-ui');
                    const first = find(chat.shadowRoot, '[data-card="action_preview"]');
                    if (!first) return false;
                    const cards = first.getRootNode().querySelectorAll('[data-card="action_preview"]');
                    const receipt = cards[arguments[0]]?.querySelector('[role="status"]');
                    return receipt?.dataset.tone === arguments[1];
                """, [index, "info" if choice == "reject" else "success"]):
                    await asyncio.sleep(0.25)
                assert await report_code(page, url) == expected
            _ = (tmp_path / "lara-receipts.png").write_bytes(await app.driver.screenshot())
    except TimeoutError:
        _ = (tmp_path / "lara-timeout.png").write_bytes(await app.driver.screenshot())
        raise
    finally:
        await app.close()


async def test_director_mail(
    ui_page_system: Page, flows_ui: AppUI, director_flow: str, tmp_path: Path,
) -> None:
    await flows_open_chat_page(ui_page_system, flows_ui, director_flow)
    await flows_chat_wait_ready(ui_page_system)
    await flows_chat_send_message(ui_page_system, SALES)
    await verify_director_mail(ui_page_system, flows_ui, tmp_path, "Продажи за 2026-01-08 — 2026-01-14")
