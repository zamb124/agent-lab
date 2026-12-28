"""Доставка в отдельный ящик локального тестового сервера с чтением обоих вложений."""

import asyncio
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4

from playwright.async_api import Page, expect

from core.types import parse_json_object
from tests.core.mail.greenmail import (
    GREENMAIL_IMAP_HOST,
    GREENMAIL_IMAP_PORT,
    GREENMAIL_MAIL_DOMAIN,
    GREENMAIL_SMTP_HOST,
    GREENMAIL_SMTP_PORT,
    greenmail_create_user,
    imap_fetch_raw,
    imap_uids,
)
from tests.ui.harness import AppUI


async def verify_director_mail(
    page: Page, flows: AppUI, directory: Path, subject: str,
) -> None:
    sender = f"sender{uuid4().hex[:12]}@{GREENMAIL_MAIL_DOMAIN}"
    recipient = f"ceo{uuid4().hex[:12]}@{GREENMAIL_MAIL_DOMAIN}"
    mailbox_password = uuid4().hex
    _ = await asyncio.gather(
        greenmail_create_user(sender, mailbox_password),
        greenmail_create_user(recipient, mailbox_password),
    )
    connected = await page.request.post(
        f"{flows.origin}/flows/api/mail/bindings/personal",
        data={
            "email_address": sender, "password": mailbox_password,
            "imap_host": GREENMAIL_IMAP_HOST, "imap_port": GREENMAIL_IMAP_PORT,
            "smtp_host": GREENMAIL_SMTP_HOST, "smtp_port": GREENMAIL_SMTP_PORT,
            "use_ssl": False, "sync_enabled": False,
        },
    )
    assert connected.ok, connected.status
    binding = parse_json_object(await connected.body(), "mail.binding")["mailbox_binding_id"]
    assert isinstance(binding, str)
    try:
        await expect(page.locator("a.fu-file")).to_have_count(3, timeout=50_000)
        originals: dict[str, bytes] = {}
        for ext in (".xlsx", ".docx"):
            link = page.locator("a.fu-file").filter(has_text=ext)
            file_id = await link.get_attribute("data-file-id")
            assert file_id
            response = await page.request.get(f"{flows.origin}/flows/api/v1/files/download/{file_id}")
            assert response.ok, response.status
            originals[ext] = await response.body()
        compose = page.locator('button[data-action="compose_report"]')
        await compose.click()
        _ = await page.locator("#fu-sender").select_option(binding, timeout=25_000)
        address = page.locator("#fu-recipient")
        await address.fill(sender)
        check = page.locator('button[data-action="preview_report"]')
        send = page.locator('button[data-action="send_report"]')
        await check.click()
        await expect(send).to_be_visible(timeout=25_000)
        await compose.click()
        await expect(address).to_have_value(sender, timeout=25_000)
        await expect(page.locator("#fu-sender")).to_have_value(binding)
        await address.fill(recipient)
        _ = await page.screenshot(path=directory / "mail-compose.png", animations="disabled")
        await check.click()
        await expect(send).to_be_visible(timeout=25_000)
        preview = page.locator('[data-card="action_preview"]')
        for field, value in (("Кому", recipient), ("От кого", sender)):
            await expect(preview.locator(f'dt:text-is("{field}") + dd')).to_have_text(value)
        await expect(page.locator("a.fu-file")).to_have_count(2)
        assert await imap_uids(recipient, mailbox_password, folder="INBOX") == []
        assert await imap_uids(sender, mailbox_password, folder="INBOX") == []
        _ = await page.screenshot(path=directory / "mail-preview.png", animations="disabled")
        viewport = page.viewport_size
        assert viewport is not None
        for width, height in ((390, 844), (320, 652)):
            await page.set_viewport_size({"width": width, "height": height})
            await preview.scroll_into_view_if_needed()
            assert await preview.evaluate("node => node.scrollWidth <= node.clientWidth")
            _ = await page.screenshot(path=directory / f"mail-review-{width}.png", animations="disabled")
            await send.scroll_into_view_if_needed()
            box = await send.bounding_box()
            assert box and 0 <= box["x"] and box["x"] + box["width"] <= width
            _ = await page.screenshot(path=directory / f"mail-files-{width}.png", animations="disabled")
        await page.set_viewport_size(viewport)
        await send.click()
        await expect(page.get_by_text("Отчёт отправлен", exact=False).first).to_be_visible(timeout=35_000)
        _ = await page.screenshot(path=directory / "mail-delivered.png", animations="disabled")
        raw = await imap_fetch_raw(recipient, mailbox_password, folder="INBOX", timeout=20)
        message = BytesParser(policy=policy.default).parsebytes(raw)
        headers = dict(message.items())
        assert headers["Subject"] == subject
        assert headers["To"] == recipient
        assert "Cc" not in headers and "Bcc" not in headers
        assert sender in headers["From"]
        body = message.get_body(preferencelist=("plain",))
        assert body is not None
        text = body.get_payload(decode=True)
        assert isinstance(text, bytes)
        assert "Выручка" in text.decode("utf-8") and "96 000" in text.decode("utf-8").replace("\u00a0", " ")
        attachments = list(message.iter_attachments())
        assert len(attachments) == 2
        received = {Path(part.get_filename() or "").suffix: part.get_payload(decode=True) for part in attachments}
        assert received == originals
        await compose.click()
        await expect(page.get_by_text("Это письмо уже отправлено", exact=False).first).to_be_visible(timeout=20_000)
        for address, folder in ((recipient, "INBOX"), (sender, "Sent")):
            _ = await imap_fetch_raw(address, mailbox_password, folder=folder)
    finally:
        _ = await page.screenshot(path=directory / "mail-result.png")
