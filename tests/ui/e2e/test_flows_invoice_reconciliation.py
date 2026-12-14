"""Настоящий запуск сверки двух реестров с проверкой сохранённой книги."""

import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook
from playwright.async_api import Page, expect

from core.types import parse_json_object, require_json_array, require_json_object
from tests.ui.desktop.native_chat import FIND, open_native_chat, send_native_message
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
    pytest.mark.timeout(180),
]

BILLS = """счёт;валюта;сумма
001;RUB;100,01
002;EUR;80
003;USD;25
004;RUB;120
005;RUB;12
006;EUR;4
006;EUR;7
007;RUB;10"""

BANK = """сумма;счёт;платёж;валюта
60;001;P-1;RUB
40,01;001;P-2;RUB
30;002;P-3;EUR
25;003;P-4;EUR
120;004;P-5;RUB
120;004;P-5;RUB
15;005;P-6;RUB
4;006;P-7;EUR
8;;P-8;RUB"""


@pytest.mark.usefixtures("native_window_slot")
@pytest.mark.parametrize("mode", ["paste", "csv", "desktop", "mapping", "handoff", "resume"])
async def test_invoice_reconciliation(
    flows_ui: AppUI,
    frontend_ui: AppUI,
    ui_page_system: Page,
    worktracker_ui: AppUI,
    ui_page_system_member: Page,
    ui_user_system_member: UiTestUser,
    unique_id: str,
    auth_token_system: str,
    mode: str,
    tmp_path: Path,
    unused_tcp_port: int,
    office_service: str,
    sandbox_services: dict[str, str],
    taskiq_worker: object,
) -> None:
    _ = office_service, sandbox_services, taskiq_worker
    page = ui_page_system
    flow_id = flows_doc_flow_id("ledger", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "invoice_reconciliation", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        if mode == "resume":
            await verify_native_adjustment(page, frontend_ui, flows_ui, flow_id, tmp_path, unused_tcp_port)
        elif mode == "handoff":
            assert ui_user_system_member.user_id
            await verify_handoff(
                page, ui_page_system_member, ui_user_system_member.user_id, worktracker_ui, flows_ui, flow_id, tmp_path,
            )
        elif mode == "mapping":
            await verify_mapping(page, flows_ui, flow_id, tmp_path)
        elif mode == "desktop":
            await verify_native_reconciliation(
                page, frontend_ui, flows_ui, flow_id, tmp_path, unused_tcp_port,
            )
        else:
            await verify_reconciliation(page, flows_ui, flow_id, mode == "csv", tmp_path)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


async def verify_reconciliation(
    page: Page, flows_ui: AppUI, flow_id: str, use_files: bool, tmp_path: Path,
) -> None:
    await flows_open_chat_page(page, flows_ui, flow_id)
    await flows_chat_wait_ready(page)
    if use_files:
        bank, bills = tmp_path / "bank.csv", tmp_path / "bills.csv"
        _ = bank.write_text(BANK, encoding="utf-8-sig")
        _ = bills.write_text(BILLS, encoding="utf-8")
        await page.locator("flow-ui-conversation input[type=file]").set_input_files([bank, bills])
        await flows_chat_send_message(page, "Сверь счета и выписку")
    else:
        await flows_chat_send_message(page, BILLS.replace("100,01", "100,001") + "\n\n" + BANK)
        await expect(page.get_by_text("с точностью до копейки", exact=False)).to_be_visible(timeout=45_000)
        await expect(page.locator("a.fu-file")).to_have_count(0)
        await flows_chat_send_message(page, BILLS + "\n\n" + BANK)
    card = page.locator("a.fu-file").filter(has_text=".xlsx")
    await expect(card).to_have_count(1, timeout=60_000)
    await expect(page.get_by_text("Платежей без зачёта · 5 из 9", exact=False)).to_be_visible()
    _ = await page.screenshot(path=tmp_path / "reconciliation.png")
    file_id = await card.get_attribute("data-file-id")
    assert file_id
    original = await verify_workbook(page, flows_ui, file_id)
    if use_files:
        await _check_next_statement(page, flows_ui, file_id, tmp_path)
        assert await verify_workbook(page, flows_ui, file_id) == original


async def _check_next_statement(page: Page, flows_ui: AppUI, previous: str, tmp_path: Path) -> None:
    """Fresh input in the same chat must not reuse the CSV attachments from the previous run."""
    await flows_chat_send_message(
        page,
        "счёт;валюта;сумма\n001;RUB;10000\n\nплатёж;счёт;валюта;сумма\nP-1;001;RUB;3000\nP-2;001;RUB;4000",
    )
    cards = page.locator("a.fu-file").filter(has_text=".xlsx")
    await expect(cards).to_have_count(2, timeout=60_000)
    current = await cards.last.get_attribute("data-file-id")
    assert current and current != previous
    response = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{current}")
    assert response.ok, response.status
    book = load_workbook(BytesIO(await response.body()), read_only=True)
    try:
        assert list(book["Счета"].values)[1:] == [("001", "Частично", "RUB", 10000, 7000, 3000, 2)]
        assert len(list(book["Платежи"].values)) == 3
    finally:
        book.close()
    _ = await page.screenshot(path=tmp_path / "next-statement.png")


async def verify_workbook(page: Page, flows_ui: AppUI, file_id: str) -> bytes:
    response = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}")
    assert response.ok, response.status
    content = await response.body()
    book = load_workbook(BytesIO(content), read_only=True)
    try:
        assert book.sheetnames == ["Счета", "Платежи"]
        bills_sheet = list(book["Счета"].values)
        assert len(bills_sheet) == 9
        assert bills_sheet[1:] == [
            ("001", "Оплачено", "RUB", 100.01, 100.01, 0, 2),
            ("002", "Частично", "EUR", 80, 30, 50, 3),
            ("003", "Проверить платежи", "USD", 25, 0, 25, 4),
            ("004", "Проверить платежи", "RUB", 120, 0, 120, 5),
            ("005", "Переплата", "RUB", 12, 15, -3, 6),
            ("006", "Повтор номера счёта", "EUR", 4, 0, None, 7),
            ("006", "Повтор номера счёта", "EUR", 7, 0, None, 8),
            ("007", "Без оплаты", "RUB", 10, 0, 10, 9),
        ]
        payments = list(book["Платежи"].values)
        assert payments[4] == ("P-4", "Разные валюты", "003", 25, "EUR", "USD", 25, 5, "4")
        assert payments[8][5:] == (None, None, 9, "7, 8")
        assert [row[1] for row in payments[1:]] == [
            "Сопоставлено", "Сопоставлено", "Сопоставлено", "Разные валюты",
            "Повтор номера платежа", "Повтор номера платежа", "Сопоставлено",
            "Несколько счетов", "Счёт не найден",
        ]
    finally:
        book.close()
    return content


async def verify_native_reconciliation(
    page: Page, frontend_ui: AppUI, flows_ui: AppUI, flow_id: str, tmp_path: Path, port: int,
) -> None:
    app = await open_native_chat(frontend_ui.origin, page, flow_id, tmp_path, port)
    try:
        await send_native_message(app, BILLS + "\n\n" + BANK)
        async with asyncio.timeout(75):
            while True:
                file_id = await app.driver.execute(FIND + """
                    const link = find(document, 'a.fu-file[data-file-id]');
                    if (!link?.textContent.includes('.xlsx')) return null;
                    link.click();
                    return link.dataset.fileId;
                """)
                if isinstance(file_id, str) and file_id:
                    break
                await asyncio.sleep(0.25)
        _ = await verify_workbook(page, flows_ui, file_id)
        async with asyncio.timeout(135):
            while not await app.driver.execute(FIND + """
                const host = find(document, 'platform-document-viewer-host');
                const frame = host && find(host.shadowRoot, 'iframe.office-frame[data-ready]');
                return host?.fileId === arguments[0] && frame?.clientWidth >= 200 && frame.clientHeight >= 80;
            """, [file_id]):
                await asyncio.sleep(0.25)
        _ = (tmp_path / "ledger-desktop.png").write_bytes(await app.driver.screenshot())
    except TimeoutError:
        _ = (tmp_path / "ledger-timeout.png").write_bytes(await app.driver.screenshot())
        raise
    finally:
        await app.close()


async def verify_mapping(page: Page, flows_ui: AppUI, flow_id: str, tmp_path: Path) -> None:
    await flows_open_chat_page(page, flows_ui, flow_id)
    await flows_chat_wait_ready(page)
    bills = "Заказ;Итого;Код;Филиал\n001;10000;RUB;Центр\n002;900;EUR;Запад"
    statement = "Сумма операции;Документ;Вал.;Банк ID\n3000;001;RUB;P1\n4000;;RUB;P2"
    await flows_chat_send_message(page, bills + "\n\n" + statement)
    card = page.locator("a.fu-file").filter(has_text=".xlsx")
    try:
        await page.get_by_role("button", name="Выбрать столбцы").click(timeout=30_000)
        submit = page.locator('[data-action="map_columns"]')
        await submit.click()
        await expect(card).to_have_count(0)
        for i, choices in enumerate((("0", "2", "1", "none"), ("1", "2", "0", "3"))):
            for j, value in enumerate(choices):
                _ = await page.locator(f"#fu-column_{i}_{j}").select_option(value)
        _ = await page.screenshot(path=tmp_path / "mapping.png")
        await submit.click()
        await expect(card).to_have_count(1, timeout=30_000)
        await expect(page.get_by_text("Платежей без зачёта · 1 из 2", exact=False)).to_be_visible()
        original = await _download_report(page, flows_ui, 0)
        await _assign_payment(page, "3")
        await expect(page.get_by_text("Зачёт невозможен", exact=False)).to_be_visible(timeout=30_000)
        await expect(card).to_have_count(1)
        await _assign_payment(page, "2", retry=True)
        await expect(card).to_have_count(2, timeout=30_000)
        assert await _download_report(page, flows_ui, 0) == original
        book = load_workbook(BytesIO(await _download_report(page, flows_ui, 1)), read_only=True)
        try:
            assert list(book["Счета"].values)[1:] == [
                ("001", "Частично", "RUB", 10000, 7000, 3000, 2),
                ("002", "Без оплаты", "EUR", 900, 0, 900, 3),
            ]
            assert list(book["Платежи"].values)[2][2] == "001"
            assert list(book["Решения"].values)[1:] == [("P2", None, "001", 4000, "RUB", 3, 2)]
        finally:
            book.close()
        _ = await page.screenshot(path=tmp_path / "allocated.png")
        _ = await page.reload()
        await flows_chat_wait_ready(page)
        await flows_chat_send_message(
            page,
            "Банк ID;Сумма операции;Документ;Вал.\nP3;200;009;EUR\n\nКод;Заказ;Филиал;Итого\nEUR;009;Центр;500",
        )
        await expect(card).to_have_count(3, timeout=30_000)
        await expect(page.get_by_text("Использовано сохранённое", exact=False)).to_be_visible()
        book = load_workbook(BytesIO(await _download_report(page, flows_ui, 2)), read_only=True)
        try:
            assert book.sheetnames == ["Счета", "Платежи"]
            assert list(book["Счета"].values)[1:] == [("009", "Частично", "EUR", 500, 200, 300, 2)]
        finally:
            book.close()
    finally:
        _ = await page.screenshot(path=tmp_path / "reuse.png")


async def _assign_payment(page: Page, bill: str, *, retry: bool = False) -> None:
    label = "Исправить выбор" if retry else "Разобрать платежи"
    await page.get_by_role("button", name=label).click()
    _ = await page.locator("#fu-payment").select_option("3")
    _ = await page.locator("#fu-bill").select_option(bill)
    await page.locator('[data-action="allocate"]').click()


async def _download_report(page: Page, flows_ui: AppUI, index: int) -> bytes:
    f = page.locator("a.fu-file").filter(has_text=".xlsx").nth(index)
    file_id = await f.get_attribute("data-file-id")
    assert file_id
    response = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}")
    assert response.ok, response.status
    return await response.body()


async def verify_handoff(
    page: Page, recipient: Page, recipient_id: str, tracker: AppUI, flows: AppUI, flow_id: str, tmp_path: Path,
) -> None:
    api = tracker.origin + WORKTRACKER_API_PREFIX
    created = await page.request.post(
        f"{api}/work-queues", data={"name": "Бухгалтерия", "slug": flow_id.replace("_", "-")},
    )
    assert created.status == 201
    queue_id = parse_json_object(await created.body(), "queue")["work_queue_id"]
    assert isinstance(queue_id, str)
    joined = await page.request.post(
        f"{api}/work-queues/{queue_id}/members",
        data={"member": {"actor_kind": "user", "user_id": recipient_id}, "role": "member"},
    )
    assert joined.ok, joined.status

    async def inbox() -> list[object]:
        response = await recipient.request.get(f"{api}/work-items", params={"work_queue_id": queue_id})
        assert response.ok, response.status
        return list(require_json_array(parse_json_object(await response.body(), "inbox")["items"], "items"))

    await flows_open_chat_page(page, flows, flow_id)
    await flows_chat_wait_ready(page)
    await flows_chat_send_message(page, BILLS + "\n\n" + BANK)
    try:
        forward = page.get_by_role("button", name="Передать бухгалтеру…")
        await forward.click(timeout=35_000)
        _ = await page.locator("#fu-queue").select_option(queue_id, timeout=20_000)
        assert await inbox() == []
        _ = await page.screenshot(path=tmp_path / "approval.png")
        await page.locator('[data-action="send_queue"]').click()
        await expect(page.get_by_text("Передано в очередь", exact=False).first).to_be_visible(timeout=25_000)
        rows = await inbox()
        assert len(rows) == 1
        item = require_json_object(rows[0], "assigned")
        assert item["title"] == "Сверка · проверить платежи без зачёта (5)"
        assert require_json_object(item["assignment"], "assignment")["work_queue_id"] == queue_id
        assert item["attachments"] == []
        receipt = page.locator(f'a[href="/worktracker/tasks/{item["work_item_id"]}"]')
        await expect(receipt).to_be_in_viewport(ratio=0.95)
        description = item["description"]
        assert isinstance(description, str)
        assert [line.split(" · ")[1] for line in description.splitlines()] == ["P-4", "P-5", "P-5", "P-7", "P-8"]
        await forward.click()
        await expect(page.get_by_text("Задача уже создана", exact=False).first).to_be_visible(timeout=25_000)
        await expect(receipt).to_have_count(2)
        await expect(receipt.last).to_be_in_viewport(ratio=0.95)
        assert await inbox() == rows
    finally:
        _ = await page.screenshot(path=tmp_path / "handoff.png")


async def verify_native_adjustment(
    page: Page, home: AppUI, flows: AppUI, flow_id: str, tmp_path: Path, port: int,
) -> None:
    await flows_open_chat_page(page, flows, flow_id)
    await flows_chat_wait_ready(page)
    await flows_chat_send_message(page, BILLS + "\n\n" + BANK)
    cards = page.locator("a.fu-file").filter(has_text=".xlsx")
    await expect(cards).to_have_count(1, timeout=45_000)
    original = await _download_report(page, flows, 0)
    context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
    assert context
    app = await open_native_chat(home.origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(80):
            for action in ("resume-session", "open_review"):
                while not await app.driver.execute(FIND + """
                    const button = find(document, 'button[data-action="' + arguments[0] + '"]:enabled');
                    if (!button) return false;
                    button.click();
                    return true;
                """, [action]):
                    await asyncio.sleep(0.25)
            while not await app.driver.execute(FIND + """
                const chat = find(document, 'platform-flow-ui');
                if (chat?.getAttribute('context-id') !== arguments[0]) return false;
                const payment = find(document, '#fu-payment');
                const bill = find(document, '#fu-bill');
                if (!payment || !bill || !find(document, 'button[data-action="allocate"]:enabled')) return false;
                payment.value = '10';
                payment.dispatchEvent(new Event('change', {bubbles: true}));
                bill.value = '9';
                bill.dispatchEvent(new Event('change', {bubbles: true}));
                return true;
            """, [context]):
                await asyncio.sleep(0.25)
            assert await app.driver.execute(FIND + """
                return ['#fu-payment', '#fu-bill'].every(id => {
                    const field = find(document, id);
                    return field.getBoundingClientRect().height >= 40;
                });
            """) is True
            _ = (tmp_path / "native-pair.png").write_bytes(await app.driver.screenshot())
            _ = await app.driver.execute(FIND + """
                find(document, 'button[data-action="allocate"]:enabled').click();
            """)
            while not await app.driver.execute(FIND + """
                const link = find(document, 'a.fu-file');
                return link?.getRootNode().querySelectorAll('a.fu-file').length === 2;
            """):
                await asyncio.sleep(0.25)
            _ = (tmp_path / "native-result.png").write_bytes(await app.driver.screenshot())
    except TimeoutError:
        _ = (tmp_path / "native-failure.png").write_bytes(await app.driver.screenshot())
        raise
    finally:
        await app.close()
    _ = await page.reload()
    await flows_chat_wait_ready(page)
    await expect(cards).to_have_count(2, timeout=20_000)
    assert await _download_report(page, flows, 0) == original
    book = load_workbook(BytesIO(await _download_report(page, flows, 1)), read_only=True)
    try:
        assert list(book["Счета"].values)[8] == ("007", "Частично", "RUB", 10, 8, 2, 9)
        assert list(book["Решения"].values)[1:] == [("P-8", None, "007", 8, "RUB", 10, 9)]
    finally:
        book.close()
