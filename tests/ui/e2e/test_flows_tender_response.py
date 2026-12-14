"""S09. Одна сотня требований, продолжение диалога и правка отдельных строк."""

import asyncio
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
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


async def download(page: Page, flows: AppUI, suffix: str, version: int) -> bytes:
    cards = page.locator("a.fu-file").filter(has_text=suffix)
    card = cards.nth(version - 1)
    await expect(card).to_be_attached(timeout=45_000)
    fid = await card.get_attribute("data-file-id")
    assert fid
    response = await page.request.get(f"{flows.origin}/flows/api/v1/files/download/{fid}")
    assert response.ok, response.status
    return await response.body()


async def check_draft(page: Page, flows: AppUI, version: int) -> bytes:
    binary = await download(page, flows, ".xlsx", version)
    book = load_workbook(BytesIO(binary))
    try:
        sheet = book["Требования"]
        values = list(sheet.values)[1:]
        assert [row[0] for row in values] == [f"{i:03}" for i in range(1, 101)]
        assert sum(row[4] == "Нужен ответ" for row in values) == 7
        for i, row in enumerate(values, 1):
            manual = (i == 2 and version >= 2) or (i == 3 and version == 3)
            assert row[1] == f"Поддержка региона {i}"
            if i > 93:
                assert row[2:] == (None, None, "Нужен ответ")
                continue
            assert row[2] == (f"Ответ эксперта {i}" if manual else f"Тариф {i}")
            assert row[4] == ("Вручную" if manual else "Каталог")
            link = sheet.cell(i + 1, 4).hyperlink
            assert link is not None
            assert link.target == f"https://example.org/{'expert' if manual else 'price'}/{i}"
    finally:
        book.close()
    with ZipFile(BytesIO(await download(page, flows, ".docx", version))) as archive:
        text = "".join(ElementTree.fromstring(archive.read("word/document.xml")).itertext())
        assert text.count("Нужен ответ") == 7
        assert text.count("Поддержка региона ") == 100
        assert "https://example.org/price/93" in text
        assert ("Ответ эксперта 2" in text) == (version >= 2)
        assert ("Ответ эксперта 3" in text) == (version == 3)
    return binary


async def revise_in_desktop(
    page: Page, home: AppUI, flow_id: str, tmp_path: Path, port: int, context: str,
) -> None:
    app = await open_native_chat(home.origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(80):
            for action in ("resume-session", "edit_answer"):
                while not await app.driver.execute(FIND + """
                    const button = find(document, 'button[data-action="' + arguments[0] + '"]:enabled');
                    if (!button) return false;
                    button.click();
                    return true;
                """, [action]):
                    await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                if (find(document, 'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                const select = find(document, '#fu-key');
                if (!select || select.options.length !== 101 || select.options[1].value !== '094') return false;
                select.value = '002';
                select.dispatchEvent(new Event('change', {bubbles:true}));
                for (const [id, value] of [['answer','Ответ эксперта 2'],['link','https://example.org/expert/2']]) {
                    const field = find(document, '#fu-' + id);
                    field.value = value;
                    field.dispatchEvent(new Event('input', {bubbles:true}));
                }
                return true;
            """, [context]):
                await asyncio.sleep(.25)
            _ = (tmp_path / "tender-edit.png").write_bytes(await app.driver.screenshot())
            _ = await app.driver.execute(FIND + """
                find(document, 'button[data-action="save_answer"]:enabled').click();
            """)
            while not await app.driver.execute(FIND + """
                const file = find(document, 'a.fu-file');
                return file?.getRootNode().querySelectorAll('a.fu-file').length >= 4;
            """):
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "tender-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


async def ask_expert(page: Page, tracker: AppUI, member: Page, user: str, tmp_path: Path) -> None:
    async def inbox() -> dict[str, str]:
        response = await member.request.get(
            tracker.origin + WORKTRACKER_API_PREFIX + "/work-items", params={"assignee_user_id": user},
        )
        assert response.ok, response.status
        items = require_json_array(parse_json_object(await response.body())["items"])
        tasks = [require_json_object(row) for row in items]
        return {str(row["work_item_id"]): str(row["description"]) for row in tasks
                if row["title"] == "Тендер · уточнить пункт 094"}

    before = await inbox()
    forward = page.locator('[data-action="choose_expert"]')
    await forward.last.click()
    gap = page.locator("#fu-gap")
    await expect(gap.locator("option")).to_have_count(8, timeout=20_000)
    _ = await gap.select_option("094")
    _ = await page.locator("#fu-expert").select_option(user)
    assert await inbox() == before
    _ = await page.screenshot(path=tmp_path / "tender-question.png")
    await page.locator('[data-action="assign_expert"]').click()
    await expect(page.get_by_text("Пункт 094 передан эксперту", exact=False).first).to_be_visible(timeout=20_000)
    after = await inbox()
    item_id, = after.keys() - before.keys()
    assert after[item_id] == "Поддержка региона 94\n\nПодготовьте ответ и укажите ссылку на основание."
    await expect(page.locator(f'a[href="/worktracker/tasks/{item_id}"]')).to_be_in_viewport(ratio=0.95)
    _ = await page.screenshot(path=tmp_path / "tender-assigned.png")
    await forward.last.click()
    await expect(gap.locator("option")).to_have_count(7, timeout=20_000)
    await expect(gap.locator('option[value="094"]')).to_have_count(0)
    assert await inbox() == after


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_tender_response(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
    worktracker_ui: AppUI, ui_page_system_member: Page, ui_user_system_member: UiTestUser,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("tender", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "tender_response", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await expect(page.locator("platform-flow-ui nav button.page")).to_have_count(0)
        await flows_chat_send_message(page, "номер;требование\n01;Срок\n01;Объём\n\nномер;ответ;источник")
        await expect(page.get_by_text("Нужен уникальный номер", exact=False)).to_be_visible(timeout=35_000)
        await expect(page.locator("a.fu-file")).to_have_count(0)
        requirements = tmp_path / "Требования.csv"
        answers = tmp_path / "Ответы.csv"
        _ = requirements.write_text("номер;требование\n" + "\n".join(
            f"{i:03};Поддержка региона {i}" for i in range(1, 101)), encoding="utf-8-sig")
        _ = answers.write_text("номер;ответ;источник\n" + "\n".join(
            f"{i:03};Тариф {i};https://example.org/price/{i}" for i in range(93, 0, -1)), encoding="utf-8")
        await page.locator("flow-ui-conversation input[type=file]").set_input_files([answers, requirements])
        await flows_chat_send_message(page, "Сверь требования")
        first = await check_draft(page, flows_ui, 1)
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        await revise_in_desktop(page, frontend_ui, flow_id, tmp_path, unused_tcp_port, context)
        _ = await page.reload()
        await flows_chat_wait_ready(page)
        _ = await check_draft(page, flows_ui, 2)
        edit = page.locator('[data-action="edit_answer"]')
        await edit.last.click()
        _ = await page.locator("#fu-key").select_option("003")
        await page.locator("#fu-answer").fill("Ответ эксперта 3")
        await page.locator("#fu-link").fill("https://example.org/expert/3")
        await page.locator('[data-action="save_answer"]').click()
        _ = await check_draft(page, flows_ui, 3)
        assert first == await download(page, flows_ui, ".xlsx", 1)
        await expect(page.locator("a.fu-file").filter(has_text="Ответ-3")).to_be_in_viewport(ratio=0.95)
        _ = await page.screenshot(path=tmp_path / "tender-versions.png")
        await edit.first.click()
        await expect(page.get_by_text("Эта карточка устарела", exact=False)).to_be_visible(timeout=20_000)
        await expect(page.locator("a.fu-file").filter(has_text=".xlsx")).to_have_count(3)
        assert ui_user_system_member.user_id
        await ask_expert(page, worktracker_ui, ui_page_system_member, ui_user_system_member.user_id, tmp_path)
    finally:
        _ = await page.screenshot(path=tmp_path / "tender-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
