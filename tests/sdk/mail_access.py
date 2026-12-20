"""Read the actual mailbox store through a delegated MCP grant, without an IMAP mutation."""

from datetime import UTC, datetime

import pytest
from platform_sdk.actions import AgentClient
from platform_sdk.errors import PlatformCliError

from core.mail.authz.tuples import mailbox_binding_company_link, mailbox_binding_owner_tuple
from core.mail.models import (
    CompanyMailConnection,
    MailboxBinding,
    MailboxBindingKind,
    MailConnectionScope,
    MailProvider,
    StoredMailMessage,
)


async def verify_mailbox(api: AgentClient, di, mailbox: str, owner: str) -> None:
    now = datetime.now(UTC)
    subject = "Schedule " + mailbox
    connection = CompanyMailConnection(
        company_mail_connection_id=mailbox,
        company_id="system",
        scope=MailConnectionScope.PERSONAL,
        owner_user_id=owner,
        mail_domain="example.invalid",
        provider=MailProvider.GENERIC_IMAP_SMTP,
        imap_host="imap.example.invalid",
        imap_port=993,
        smtp_host="smtp.example.invalid",
        smtp_port=465,
        supports_provision=False,
    )
    binding = MailboxBinding(
        company_id="system",
        mailbox_binding_id=mailbox,
        company_mail_connection_id=mailbox,
        kind=MailboxBindingKind.USER,
        user_id=owner,
        sync_enabled=False,
        local_part=mailbox,
        email_address=mailbox + "@example.invalid",
    )
    tuples = [
        mailbox_binding_company_link(mailbox, "system"),
        mailbox_binding_owner_tuple(mailbox, owner),
    ]
    await CompanyMailConnection.upsert_by_company_mail_connection_id(connection)
    try:
        await MailboxBinding.upsert_by_company_and_email(binding)
        await di.authz_service.write(tuples)
        try:
            for uid, folder in enumerate(("INBOX", "Sent"), 1):
                await StoredMailMessage.upsert_by_binding_folder_uid(
                    StoredMailMessage(
                        mail_message_id=f"{mailbox}_{uid}",
                        company_id="system",
                        user_id=owner,
                        mailbox_binding_id=mailbox,
                        folder=folder,
                        uid=uid,
                        thread_id=mailbox,
                        subject=subject,
                        body_text=f"Meeting {uid}",
                        synced_at=now,
                        created_at=now,
                        date_at=now,
                        unread=True,
                    )
                )
            found = await api.mail.search_messages(
                mailbox_binding_id=mailbox, q=mailbox, folder="INBOX"
            )
            assert [item["uid"] for item in found["items"]] == ["1"]
            message = await api.mail.get_message(mailbox_binding_id=mailbox, uid="1")
            assert message["body_text"] == "Meeting 1" and message["unread"]
            thread = await api.mail.get_thread(mailbox_binding_id=mailbox, uid="1")
            assert {item["body_text"] for item in thread["items"]} == {"Meeting 1", "Meeting 2"}
            assert not thread["marked_seen_uids"]
            for uid, folder in enumerate(("INBOX", "Sent"), 1):
                row = await StoredMailMessage.by_binding_folder_uid(mailbox, folder=folder, uid=uid)
                assert row is not None and row.unread
            with pytest.raises(PlatformCliError):
                await api.mail.get_message(mailbox_binding_id=mailbox + "_other", uid="1")
        finally:
            await di.authz_service.delete(tuples)
        # The data and OAuth grant still exist. Access must follow the owner's ACL.
        with pytest.raises(PlatformCliError):
            await api.mail.get_message(mailbox_binding_id=mailbox, uid="1")
    finally:
        for folder in ("INBOX", "Sent"):
            await StoredMailMessage.delete_by_binding_and_folder(mailbox, folder=folder)
        await MailboxBinding.delete_by_company_and_binding("system", mailbox)
        await CompanyMailConnection.delete_by_id(mailbox)
