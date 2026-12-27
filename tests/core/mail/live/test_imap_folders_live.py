"""Live IMAP folders: LIST + ensure idempotent on plt-* mailbox."""

from __future__ import annotations

import pytest

from core.mail.models import MailboxBinding, MailboxBindingKind, MailFolderRole
from core.mail.service import MailService

pytestmark = [pytest.mark.network, pytest.mark.timeout(180)]


@pytest.mark.asyncio
async def test_list_folders_has_inbox_and_ensure_idempotent(
    mail_live_service: MailService, mail_live_recipient: MailboxBinding,
) -> None:
    binding = mail_live_recipient
    assert binding.kind == MailboxBindingKind.USER

    # list_folders reads only the local cache. Populate it from this binding's IMAP server.
    remote = await mail_live_service.refresh_folders_from_imap(
        binding.mailbox_binding_id, company_id=binding.company_id,
    )
    listed = await mail_live_service.list_folders(
        binding.mailbox_binding_id,
        company_id=binding.company_id,
    )
    assert not listed.stale
    assert {folder.name for folder in listed.folders} == {folder.name for folder in remote.folders}
    roles = {folder.role for folder in listed.folders}
    assert MailFolderRole.INBOX in roles
    assert any(folder.name.casefold() == "inbox" for folder in listed.folders)

    first = await mail_live_service.ensure_standard_folders(
        binding.mailbox_binding_id,
        company_id=binding.company_id,
    )
    second = await mail_live_service.ensure_standard_folders(
        binding.mailbox_binding_id,
        company_id=binding.company_id,
    )
    assert first.missing_standard_roles == []
    assert second.missing_standard_roles == []
    assert {folder.name for folder in first.folders} == {
        folder.name for folder in second.folders
    }
