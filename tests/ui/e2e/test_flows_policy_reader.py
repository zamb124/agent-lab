"""S01. Проверка цитат из настоящих документов и продолжения поиска в Desktop."""

import asyncio
from io import BytesIO
from pathlib import Path

import httpx2
import pytest
from docx import Document
from playwright.async_api import Page, expect

from tests.core.files.golden.bytes import pdf_multipage_nested
from tests.office.access_helpers import create_private_catalog, patch_access_members
from tests.office.helpers import upload_office_file_bytes
from tests.ui.desktop.native_chat import FIND, open_native_chat, send_native_message
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180),
]


async def upload_rule(page: Page, directory: Path, days: int) -> None:
    path = directory / f"Правила-{days}.docx"
    doc = Document()
    _ = doc.add_heading("Регламент магазина", level=1)
    _ = doc.add_paragraph(f"Пункт 3. Срок возврата товара — {days} дней со дня покупки.")
    _ = doc.add_paragraph("Пункт 4. Обмен возможен при наличии чека.")
    doc.save(str(path))
    await page.locator("flow-ui-conversation input[type=file]").set_input_files(path)
    await flows_chat_send_message(page, "срок ВОЗВРАТА")


async def open_original(
    page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str, file_id: str,
) -> None:
    app = await open_native_chat(origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(90):
            while not await app.driver.execute(FIND + """
                const resume = find(document, 'button[data-action="resume-session"]:enabled');
                if (!resume) return false;
                resume.click();
                return true;
            """):
                await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                const chat = find(document, 'platform-flow-ui');
                return chat?.getAttribute('context-id') === arguments[0] && !!find(document,'.fu-alert');
            """, [context]):
                await asyncio.sleep(.25)
            await send_native_message(app, "Обмен")
            while not await app.driver.execute(FIND + """
                const feed = find(document, '.task-feed');
                const last = feed?.querySelector('article.task:last-of-type');
                const quote = last?.querySelector('.fu-alert');
                if (!quote?.textContent.includes('при наличии чека')) return false;
                const card = last.querySelector('a.fu-file');
                if (card?.dataset.fileId !== arguments[0]) return false;
                card.click();
                return true;
            """, [file_id]):
                await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                const host = find(document, 'platform-document-viewer-host');
                return host?.fileId === arguments[0] && !!find(document, 'iframe.office-frame[data-ready]');
            """, [file_id]):
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "policy-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_policy_reader(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("policy", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "policy_reader", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        matches = page.locator(".task-feed .fu-alert")
        await upload_rule(page, tmp_path, 14)
        await expect(matches).to_have_count(1, timeout=30_000)
        await expect(matches).to_contain_text("14 дней со дня покупки")
        await flows_chat_send_message(page, "Гарантийный срок")
        await expect(page.get_by_text("Точной фразы в тексте нет", exact=False)).to_be_visible(timeout=30_000)
        await expect(matches).to_have_count(1)
        await upload_rule(page, tmp_path, 30)
        await expect(page.get_by_text("Источник изменился", exact=False)).to_be_visible(timeout=30_000)
        await expect(matches).to_have_count(2)
        await expect(matches.last).to_contain_text("30 дней со дня покупки")
        await expect(matches.first).to_contain_text("14 дней со дня покупки")
        card = page.locator(".cards a.fu-file").last
        file_id = await card.get_attribute("data-file-id")
        assert file_id and file_id != await page.locator(".cards a.fu-file").first.get_attribute("data-file-id")
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        _ = await page.screenshot(path=tmp_path / "policy-web.png")
        await open_original(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context, file_id)
        _ = await page.reload()
        await flows_chat_wait_ready(page)
        await expect(matches).to_have_count(3, timeout=25_000)
        await expect(matches.last).to_contain_text("при наличии чека")
        await card.click()
        await page.bring_to_front()
        editor = page.locator(".workspace-document").frame_locator('iframe[name="frameEditor"]')
        await expect(editor.locator("#id_viewer")).to_be_visible(timeout=45_000)
    finally:
        _ = await page.screenshot(path=tmp_path / "policy-source.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker")
async def test_policy_pdf(
    flows_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str, tmp_path: Path,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("manual", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "policy_reader", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        pdf = tmp_path / "Pricing.pdf"
        _ = pdf.write_bytes(pdf_multipage_nested("Pricing"))
        await page.locator("flow-ui-conversation input[type=file]").set_input_files(pdf)
        await flows_chat_send_message(page, "pricing_p1")
        matches = page.locator(".task-feed .fu-alert")
        await expect(matches.first).to_contain_text("Страница 2", timeout=45_000)
        await expect(matches.first).to_contain_text("Pricing_p1")
        await expect(matches).to_have_count(1)
        await expect(page.locator(".cards a.fu-file")).to_contain_text("Pricing.pdf")
    finally:
        _ = await page.screenshot(path=tmp_path / "policy-pdf.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service")
async def test_policy_access_revoked(
    flows_ui: AppUI, office_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, unique_id: str, auth_token_system: str, tmp_path: Path,
) -> None:
    reader = ui_page_system_member
    user = ui_user_system_member.user_id
    assert user
    flow_id = flows_doc_flow_id("terms", unique_id)
    installed = await ui_page_system.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "policy_reader", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        async with httpx2.AsyncClient(
            base_url=office_ui.origin, cookies={"auth_token": auth_token_system}, timeout=60,
        ) as client:
            headers = {"X-Platform-Namespace": "default"}
            catalog = await create_private_catalog(client, headers, unique_id)
            document = Document()
            _ = document.add_paragraph("Согласование сметы занимает 8 рабочих дней.")
            stream = BytesIO()
            document.save(stream)
            stored = await upload_office_file_bytes(
                client, headers, filename="Сроки.docx", content=stream.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
            fid = stored["file_id"]
            assert isinstance(fid, str)
            bound = await client.post(
                "/documents/api/v1/documents", headers=headers,
                json={"file_id": fid, "title": "Сроки", "catalog_id": catalog},
            )
            assert bound.status_code == 200, bound.status_code
            access = f"/documents/api/v1/documents/{fid}/access"
            _ = await patch_access_members(client, headers, resource_path=access,
                                           members=[{"user_id": user, "relation": "viewer"}])
            await flows_open_chat_page(reader, flows_ui, flow_id)
            await flows_chat_wait_ready(reader)
            await flows_chat_send_message(reader, f"/documents/edit/{fid}\nСогласование")
            quotes = reader.locator(".fu-alert")
            await expect(quotes).to_contain_text("8 рабочих дней", timeout=30_000)
            bar = await reader.locator("platform-flow-ui .topbar").bounding_box()
            first = await reader.locator(".task-feed .bubble.user").first.bounding_box()
            assert bar and first and bar["y"] + bar["height"] <= first["y"]
            await expect(reader.locator(f'.cards a[data-file-id="{fid}"]')).to_have_count(1)
            _ = await patch_access_members(client, headers, resource_path=access, members=[])
            denied = await reader.request.get(office_ui.origin + access, headers=headers)
            assert denied.status == 403, denied.status
            await flows_chat_send_message(reader, "Согласование")
            last = reader.locator("article.task").last
            await expect(last).to_contain_text("Проверьте доступ", timeout=30_000)
            await expect(last).not_to_contain_text("8 рабочих дней")
            await expect(last.locator(".fu-alert, a.fu-file")).to_have_count(0)
            await expect(quotes).to_have_count(1)
    finally:
        _ = await reader.screenshot(path=tmp_path / "policy-access.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
