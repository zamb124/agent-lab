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
    greenmail_ensure_user,
    imap_client,
    imap_logout_quietly,
)
from tests.ui.harness import AppUI


async def _only_message(address: str, password: str, folder: str) -> bytes | None:
    """Новый ящик на каждый тест. Любое второе письмо считается повтором."""
    client = await imap_client(address, password)
    try:
        assert (await client.select(folder)).result == "OK"
        found = await client.search("ALL")
        assert found.result == "OK"
        numbers = found.lines[0].split()
        if not numbers:
            return None
        assert len(numbers) == 1
        fetched = await client.uid("fetch", "1:*", "(BODY.PEEK[])")
        assert fetched.result == "OK"
        payload = fetched.lines[1]
        assert isinstance(payload, (bytes, bytearray))
        return bytes(payload)
    finally:
        await imap_logout_quietly(client)


async def verify_director_mail(
    page: Page, flows: AppUI, directory: Path, subject: str,
) -> None:
    sender = f"sender{uuid4().hex[:12]}@{GREENMAIL_MAIL_DOMAIN}"
    recipient = f"ceo{uuid4().hex[:12]}@{GREENMAIL_MAIL_DOMAIN}"
    mailbox_password = uuid4().hex
    await greenmail_ensure_user(sender, mailbox_password)
    await greenmail_ensure_user(recipient, mailbox_password)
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
        await page.locator("#fu-recipient").fill(recipient)
        await page.locator('button[data-action="preview_report"]').click()
        send = page.locator('button[data-action="send_report"]')
        await expect(send).to_be_visible(timeout=25_000)
        await expect(page.get_by_text(recipient, exact=False).first).to_be_visible()
        await expect(page.locator("a.fu-file")).to_have_count(2)
        assert await _only_message(recipient, mailbox_password, "INBOX") is None
        _ = await page.screenshot(path=directory / "mail-preview.png")
        await send.click()
        await expect(page.get_by_text("Отчёт отправлен", exact=False).first).to_be_visible(timeout=35_000)
        async with asyncio.timeout(20):
            while True:
                raw = await _only_message(recipient, mailbox_password, "INBOX")
                if raw:
                    break
                await asyncio.sleep(0.5)
        message = BytesParser(policy=policy.default).parsebytes(raw)
        headers = dict(message.items())
        assert headers["Subject"] == subject
        assert headers["To"] == recipient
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
            assert await _only_message(address, mailbox_password, folder) is not None
    finally:
        _ = await page.screenshot(path=directory / "mail-result.png")
