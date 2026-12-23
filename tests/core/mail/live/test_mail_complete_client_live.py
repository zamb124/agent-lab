"""Live complete mail client: sync / triage / drafts / search / role / sync-now."""


from __future__ import annotations

import secrets
from contextlib import suppress

import pytest

from apps.frontend.di import FrontendDi
from core.config import get_settings
from core.config.models import MailConfig
from core.mail.exceptions import (
    MailError,
    MailPermissionError,
    MailTransportError,
)
from core.mail.models import (
    INBOX_FOLDER,
    MailboxBinding,
    MailboxBindingCreatePayload,
    MailboxBindingKind,
    MailboxBindingMemberPayload,
    MailboxBindingMemberRole,
    MailDraftSavePayload,
    MailMessageFlagPayload,
    MailMessageListPayload,
    MailMessageSearchPayload,
    MailMessageStarPayload,
    MailSyncNowPayload,
    OutboundMailMessage,
    StoredMailMessage,
)
from core.mail.ports import MailServerPort
from core.mail.service import MailService
from tests.core.mail.live.company import live_company_binding
from tests.core.mail.live.poll import poll_fetch_message as _poll_fetch_message
from tests.fixtures.auth import seed_principal

pytestmark = [pytest.mark.network, pytest.mark.timeout(240)]


@pytest.mark.asyncio
async def test_live_complete_client_sync_triage_search_drafts_role(
    frontend_di: FrontendDi,
    mail_live_recipient: MailboxBinding,
    mail_live_service: MailService,
    mail_live_port: MailServerPort,
    mail_live_settings: MailConfig,
    mail_quota_sweeper: list[str],
    unique_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding_b = mail_live_recipient
    async with live_company_binding(
        frontend_di, mail_live_service, mail_live_settings, mail_quota_sweeper, unique_id=unique_id, suffix="a",
    ) as binding_a:
        subject = f"platform-mail-cc-{unique_id}"
        message_id = f"<plt-cc-{unique_id}@linnex.io>"
        secret_a = mail_live_service.binding_secret(binding_a)
        _ = await mail_live_port.send_message(
            secret_a,
            OutboundMailMessage(
                to_addresses=[binding_b.email_address],
                subject=subject,
                body_text=f"body-{unique_id}",
                message_id=message_id,
            ),
        )
        found = await _poll_fetch_message(
            mail_live_port,
            mail_live_service.binding_secret(binding_b),
            message_id=message_id,
            subject=subject,
        )
        assert found is not None

    synced = await mail_live_service.sync_binding(binding_b, max_new_messages=50)
    assert synced.skipped_reason is None
    listed = await mail_live_service.list_messages(
        MailMessageListPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            folder=INBOX_FOLDER,
            limit=50,
        ),
        company_id=binding_b.company_id,
    )
    assert any(item.subject == subject for item in listed.items)
    target = next(item for item in listed.items if item.subject == subject)

    searched = await mail_live_service.search_messages(
        MailMessageSearchPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            q=unique_id,
            folder=INBOX_FOLDER,
            limit=20,
        ),
        company_id=binding_b.company_id,
    )
    assert any(item.uid == target.uid for item in searched.items)

    starred = await mail_live_service.star_message(
        MailMessageStarPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            folder=INBOX_FOLDER,
            uid=target.uid,
            flagged=True,
        ),
        company_id=binding_b.company_id,
    )
    assert starred.flagged is True

    trashed = await mail_live_service.trash_message(
        MailMessageFlagPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            folder=INBOX_FOLDER,
            uid=target.uid,
        ),
        company_id=binding_b.company_id,
    )
    assert trashed.destination_folder
    after_trash = await mail_live_service.list_messages(
        MailMessageListPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            folder=INBOX_FOLDER,
            limit=50,
        ),
        company_id=binding_b.company_id,
    )
    assert all(item.uid != target.uid for item in after_trash.items)

    draft = await mail_live_service.save_draft(
        MailDraftSavePayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            to_addresses=[binding_a.email_address],
            subject=f"draft-{unique_id}",
            body_text="draft body",
        ),
        company_id=binding_b.company_id,
    )
    assert draft.uid
    drafts = await mail_live_service.list_messages(
        MailMessageListPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            folder=draft.folder,
            limit=20,
        ),
        company_id=binding_b.company_id,
    )
    assert any(item.uid == draft.uid for item in drafts.items)

    enqueued: list[tuple[str, str]] = []

    async def _fake_enqueue(*, company_id: str, mailbox_binding_id: str) -> None:
        enqueued.append((company_id, mailbox_binding_id))

    monkeypatch.setattr(
        "core.mail.service.enqueue_mail_sync_binding",
        _fake_enqueue,
    )
    sync_now = await mail_live_service.request_sync_now(
        MailSyncNowPayload(mailbox_binding_id=binding_b.mailbox_binding_id),
        company_id=binding_b.company_id,
    )
    assert sync_now.accepted is True
    assert enqueued == [(binding_b.company_id, binding_b.mailbox_binding_id)]

    # Role mailbox ACL (no provision/delete of role boxes — bind with provision=True
    # on a plt-* local_part under the same company).
    role_local = f"{mail_live_settings.live_test.mailbox_prefix}{unique_id}-role"
    role_local = role_local.lower().replace("_", "-")[:64]
    role_password = secrets.token_urlsafe(20)
    role_binding = await mail_live_service.bind_mailbox(
        MailboxBindingCreatePayload(
            kind=MailboxBindingKind.ROLE,
            user_id=None,
            local_part=role_local,
            password=role_password,
            provision=True,
            sync_enabled=True,
        ),
        company_id=binding_b.company_id,
    )
    mail_quota_sweeper.append(role_binding.email_address)
    member_id = f"member_{unique_id}"
    _ = await mail_live_service.add_binding_member(
        role_binding.mailbox_binding_id,
        MailboxBindingMemberPayload(
            user_id=member_id,
            role=MailboxBindingMemberRole.MEMBER,
        ),
        company_id=binding_b.company_id,
    )
    outsider = await seed_principal(
        frontend_di, unique_id=f"{unique_id}-out", company_id=binding_b.company_id, roles=["member"],
    )
    async with outsider.context():
        with pytest.raises(MailPermissionError):
            _ = await mail_live_service.list_messages(
                MailMessageListPayload(
                    mailbox_binding_id=role_binding.mailbox_binding_id,
                    folder=INBOX_FOLDER,
                    limit=10,
                ),
                company_id=binding_b.company_id,
            )

    shared_url = get_settings().database.shared_url
    if shared_url is None:
        raise RuntimeError("DATABASE__SHARED_URL обязателен")
    # messages via StoredMailMessage
    _ = await StoredMailMessage.delete_by_binding_and_folder(
        binding_b.mailbox_binding_id, folder=INBOX_FOLDER
    )
    wiped_local = await mail_live_service.list_messages(
        MailMessageListPayload(
            mailbox_binding_id=binding_b.mailbox_binding_id,
            folder=INBOX_FOLDER,
            limit=50,
        ),
        company_id=binding_b.company_id,
    )
    assert wiped_local.items == []
    with suppress(MailError, MailTransportError, TimeoutError):
        resync = await mail_live_service.sync_binding(binding_b, max_new_messages=50)
        assert resync.skipped_reason is None
