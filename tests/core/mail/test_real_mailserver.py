"""Реальный MTA (GreenMail в docker-compose-test): wire-level IMAPS + SMTP.

Эти тесты НЕ используют RecordingMailServerPort: MailService строит настоящий
ImapSmtpTransport через production-фабрику, TLS-цепочка верифицируется по
закоммиченному CA (tests/certs/greenmail-test-ca.pem — cert самого образа),
письма реально ходят по TCP в GreenMail и обратно. Независимая проверка —
второй aioimaplib-клиент, который логинится в тот же сервер и читает папки.

Нужен поднятый greenmail-test (make test-up).
"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

from core.mail.models import MailboxSecret, MailFetchQuery
from core.mail.transport.imap_smtp import ImapSmtpTransport
from tests.core.mail.accounts import GreenMailbox, greenmail_owner
from tests.core.mail.greenmail import (
    GREENMAIL_IMAP_HOST,
    GREENMAIL_IMAP_PORT,
    GREENMAIL_MAIL_DOMAIN,
    GREENMAIL_SMTP_HOST,
    GREENMAIL_SMTP_PORT,
    greenmail_create_user,
    greenmail_ssl_context,
    imap_folder,
    imap_uids,
    smtp_deliver,
)


@pytest_asyncio.fixture()
async def real_mail_env(di, unique_id: str) -> GreenMailbox:
    return await greenmail_owner(di, unique_id, prefix="gm")


@pytest.mark.asyncio
async def test_real_send_delivers_and_appends_sent(
    real_mail_env, unique_id: str
) -> None:
    """send_message: SMTP → MTA → INBOX получателя, APPEND → Sent отправителя."""
    client, binding = real_mail_env.client, real_mail_env.binding
    sender_email, password = binding.email_address, real_mail_env.password
    recipient = f"lead{unique_id}@{GREENMAIL_MAIL_DOMAIN}"
    recipient_password = "lead-pass"
    await greenmail_create_user(recipient, recipient_password)

    subject = f"real-send-{unique_id}"
    result = await client.send(
        mailbox_binding_id=binding.mailbox_binding_id,
        to_addresses=[recipient],
        subject=subject,
        body_text="Текст продажного письма",
        body_html="<b>Текст продажного письма</b>",
        sender_display_name="Platform Sales",
    )
    assert result["accepted"] == [recipient]
    assert result["from_address"] == sender_email

    # Независимая проверка: получатель видит письмо в своём INBOX по IMAP.
    uids = await imap_uids(
        recipient, recipient_password, folder="INBOX", subject=subject, timeout=10,
    )
    assert uids, "SMTP-доставка не подтверждена реальным IMAP-фетчем"

    # Отправитель: копия в Sent по реальному APPEND (ранее этот путь был недоступен).
    sent_uids = await imap_uids(
        sender_email, password, folder="Sent", subject=subject
    )
    assert sent_uids, "Sent-копия не найдена на сервере после APPEND"


@pytest.mark.asyncio
async def test_real_inbound_sync_read_flags_move(real_mail_env, unique_id: str) -> None:
    """Полный read-path: SMTP in → IMAP sync → local read → flags/move на сервере."""
    client, binding = real_mail_env.client, real_mail_env.binding
    email_address, password = binding.email_address, real_mail_env.password
    service = real_mail_env.service
    subject = f"real-inbound-{unique_id}"
    await smtp_deliver(
        to_address=email_address,
        from_address="customer@external.example",
        subject=subject,
        body="Входящий запрос от клиента",
    )
    _ = await imap_uids(
        email_address, password, folder="INBOX", subject=subject, timeout=10,
    )

    # Реальный IMAP-fetch → persist → local-first чтение.
    sync = await service.sync_binding(binding, max_new_messages=50)
    assert sync.skipped_reason is None, f"sync skipped: {sync.skipped_reason}"

    # Folders — реальный LIST + CREATE стандартных папок на сервере.
    ensured = await service.ensure_standard_folders(
        binding.mailbox_binding_id,
        company_id=binding.company_id,
    )
    names = {f.name for f in ensured.folders}
    assert "INBOX" in names
    assert "Sent" in names, "ensure_standard_folders должен создать Sent на сервере"
    folders = await client.list_folders(mailbox_binding_id=binding.mailbox_binding_id)
    cached_names = {f.get("name") for f in folders.get("folders", [])}
    assert "Sent" in cached_names
    listed = await client.list_messages(
        mailbox_binding_id=binding.mailbox_binding_id, folder="INBOX"
    )
    items = listed.get("items") or []
    inbound = next((m for m in items if m.get("subject") == subject), None)
    assert inbound is not None, f"письмо {subject} не найдено в list_messages"
    uid = str(inbound["uid"])

    message = await client.get_message(
        mailbox_binding_id=binding.mailbox_binding_id, uid=uid, folder="INBOX"
    )
    assert "запрос от клиента" in (message.get("body_text") or "")

    found = await client.search_messages(
        mailbox_binding_id=binding.mailbox_binding_id, q="клиента", folder="INBOX"
    )
    hits = found.get("items") or []
    assert any(m.get("subject") == subject for m in hits)

    # Флаги: mark_seen → реальный UID STORE на сервере.
    _ = await client.set_flags(
        mailbox_binding_id=binding.mailbox_binding_id, uid=uid, folder="INBOX", seen=True
    )
    async with imap_folder(email_address, password, "INBOX") as check, asyncio.timeout(10):
        while True:
            fetch = await check.uid("fetch", uid, "(FLAGS)")
            assert fetch.result == "OK", fetch
            line = b" ".join(
                item for item in fetch.lines if isinstance(item, (bytes, bytearray))
            )
            if b"\\Seen" in line:
                break

    # Move: реальный UID COPY+STORE\Deleted+EXPUNGE в Trash.
    _ = await client.move_message(
        mailbox_binding_id=binding.mailbox_binding_id,
        uid=uid,
        folder="INBOX",
        destination_folder="Trash",
    )
    _ = await imap_uids(
        email_address, password, folder="Trash", subject=subject, timeout=10,
    )
    remaining = await imap_uids(
        email_address, password, folder="INBOX", subject=subject
    )
    assert remaining == [], "письмо должно исчезнуть из INBOX после move"


@pytest.mark.asyncio
async def test_real_save_draft(real_mail_env, unique_id: str) -> None:
    """save_draft → реальный APPEND в Drafts с флагом \\Draft."""
    client, binding = real_mail_env.client, real_mail_env.binding
    email_address, password = binding.email_address, real_mail_env.password
    subject = f"real-draft-{unique_id}"
    draft = await client.save_draft(
        mailbox_binding_id=binding.mailbox_binding_id,
        to_addresses=["someone@example.com"],
        subject=subject,
        body_text="Черновик ответа",
    )
    assert draft.get("uid") or draft.get("mailbox_binding_id")

    uids = await imap_uids(
        email_address, password, folder="Drafts", subject=subject
    )
    assert uids, "черновик не найден в Drafts на сервере"


@pytest.mark.asyncio
async def test_real_personal_connect_and_healthcheck(
    real_mail_env, unique_id: str
) -> None:
    """connect_personal → реальный IMAP+SMTP login-probe → binding; затем healthcheck."""
    client = real_mail_env.client
    personal_email = f"p{unique_id}@{GREENMAIL_MAIL_DOMAIN}"
    personal_password = "personal-pass"
    await greenmail_create_user(personal_email, personal_password)

    connected = await client.connect_personal(
        email_address=personal_email,
        password=personal_password,
        imap_host=GREENMAIL_IMAP_HOST,
        imap_port=GREENMAIL_IMAP_PORT,
        smtp_host=GREENMAIL_SMTP_HOST,
        smtp_port=GREENMAIL_SMTP_PORT,
        use_ssl=False,
    )
    personal_binding_id = str(connected.get("mailbox_binding_id") or "")
    assert personal_binding_id, "personal binding не создан после реального login-probe"

    health = await client.healthcheck_binding(mailbox_binding_id=personal_binding_id)
    assert health.get("imap_ok") is True, health
    assert health.get("smtp_ok") is True, health


async def test_filtered_imap_limits_matches_not_recent_messages(unique_id: str) -> None:
    """A matching message can be older than the most recent page of a busy inbox."""
    address = f"search{unique_id}@{GREENMAIL_MAIL_DOMAIN}"
    secret = MailboxSecret(email_address=address, password=unique_id)
    await greenmail_create_user(address, secret.password)
    transport = ImapSmtpTransport(
        imap_host=GREENMAIL_IMAP_HOST, imap_port=GREENMAIL_IMAP_PORT,
        smtp_host=GREENMAIL_SMTP_HOST, smtp_port=GREENMAIL_SMTP_PORT,
        imap_ssl_context=greenmail_ssl_context(),
    )
    subject = f"target-{unique_id}"
    # SEARCH is case insensitive. A more recent candidate can fail the exact predicate.
    for title in (subject, subject.upper(), *(f"later-{i}" for i in range(5))):
        await smtp_deliver(to_address=address, from_address="sender@gm.test", subject=title, body=title)
    await imap_uids(address, secret.password, folder="INBOX", subject="later-4", timeout=10)
    for query in (
        MailFetchQuery(subject_contains=subject, limit=1, include_bodies=False),
        MailFetchQuery(message_id=f"<inbound-{subject}@external>", limit=1),
    ):
        (message,) = await transport.fetch_messages(secret, query)
        assert message.subject == subject
        assert message.message_id == f"<inbound-{subject}@external>"
        assert (message.body_text is not None) == query.include_bodies
