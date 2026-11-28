"""Страница писем: дата вниз, при равной дате uid вниз, письма без даты в конце."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from core.mail.models.stored_mail_message import StoredMailMessage
from core.mail.service import decode_mail_list_cursor, encode_mail_list_cursor


def _message(
    *,
    mail_message_id: str,
    binding_id: str,
    company_id: str,
    folder: str,
    uid: int,
    date_at: datetime | None,
    subject: str,
) -> StoredMailMessage:
    now = datetime.now(timezone.utc)
    return StoredMailMessage(
        mail_message_id=mail_message_id,
        company_id=company_id,
        mailbox_binding_id=binding_id,
        folder=folder,
        uid=uid,
        thread_id=f"th-{mail_message_id}",
        subject=subject,
        date_at=date_at,
        synced_at=now,
        created_at=now,
    )


async def test_mail_folder_page_orders_dates_then_nulls(unique_id: str) -> None:
    """Курсор страницы совпадает с encode_mail_list_cursor и не захватывает чужую папку."""
    binding_id = f"mailbind_cur_{unique_id}"
    company_id = f"mailco_{unique_id}"
    newer = datetime(2026, 4, 2, tzinfo=timezone.utc)
    older = datetime(2026, 4, 1, tzinfo=timezone.utc)
    rows = [
        _message(
            mail_message_id=f"dated-new-{unique_id}",
            binding_id=binding_id,
            company_id=company_id,
            folder="INBOX",
            uid=1,
            date_at=newer,
            subject="new",
        ),
        _message(
            mail_message_id=f"dated-high-{unique_id}",
            binding_id=binding_id,
            company_id=company_id,
            folder="INBOX",
            uid=9,
            date_at=older,
            subject="high",
        ),
        _message(
            mail_message_id=f"dated-low-{unique_id}",
            binding_id=binding_id,
            company_id=company_id,
            folder="INBOX",
            uid=2,
            date_at=older,
            subject="low",
        ),
        _message(
            mail_message_id=f"null-high-{unique_id}",
            binding_id=binding_id,
            company_id=company_id,
            folder="INBOX",
            uid=8,
            date_at=None,
            subject="null-high",
        ),
        _message(
            mail_message_id=f"null-low-{unique_id}",
            binding_id=binding_id,
            company_id=company_id,
            folder="INBOX",
            uid=3,
            date_at=None,
            subject="null-low",
        ),
        _message(
            mail_message_id=f"sent-{unique_id}",
            binding_id=binding_id,
            company_id=company_id,
            folder="Sent",
            uid=1,
            date_at=newer,
            subject="sent",
        ),
    ]
    expected = [row.mail_message_id for row in rows[:5]]
    try:
        for row in rows:
            _ = await StoredMailMessage.upsert_by_binding_folder_uid(row)
        seen: list[str] = []
        before_date: datetime | None = None
        before_uid: int | None = None
        for _ in range(len(expected)):
            fetched = await StoredMailMessage.list_for_folder_by_date_at_and_uid_desc_over_limit(
                binding_id,
                folder="INBOX",
                limit=1,
                before_date=before_date,
                before_uid=before_uid,
            )
            assert len(fetched) >= 1
            head = fetched[0]
            seen.append(head.mail_message_id)
            has_more = len(fetched) > 1
            if not has_more:
                assert head.date_at is None
                assert head.uid == 3
                break
            cursor = encode_mail_list_cursor(date_at=head.date_at, uid=head.uid)
            before_date, before_uid = decode_mail_list_cursor(cursor)
        assert seen == expected
        with pytest.raises(ValueError, match="Invalid cursor"):
            _ = decode_mail_list_cursor("not-a-cursor")
    finally:
        _ = await StoredMailMessage.objects.filter(mailbox_binding_id=binding_id).delete()


async def test_mail_search_cursor_keeps_null_dates_after_dated_page(unique_id: str) -> None:
    """После датированного письма поиск отдаёт письмо без даты, даже если его uid больше."""
    binding_id = f"mailbind_qcur_{unique_id}"
    company_id = f"mailco_{unique_id}"
    token = f"tok{unique_id}"
    dated = datetime(2026, 5, 1, tzinfo=timezone.utc)
    first = _message(
        mail_message_id=f"q-dated-{unique_id}",
        binding_id=binding_id,
        company_id=company_id,
        folder="INBOX",
        uid=1,
        date_at=dated,
        subject=f"Dated {token}",
    )
    null_mail = _message(
        mail_message_id=f"q-null-{unique_id}",
        binding_id=binding_id,
        company_id=company_id,
        folder="INBOX",
        uid=40,
        date_at=None,
        subject=f"Undated {token}",
    )
    try:
        _ = await StoredMailMessage.upsert_by_binding_folder_uid(first)
        _ = await StoredMailMessage.upsert_by_binding_folder_uid(null_mail)
        page = await StoredMailMessage.list_query_matches_by_date_at_and_uid_desc_over_limit(
            binding_id,
            q=token,
            folder="INBOX",
            limit=1,
        )
        assert [row.mail_message_id for row in page[:1]] == [first.mail_message_id]
        cursor_date, cursor_uid = decode_mail_list_cursor(
            encode_mail_list_cursor(date_at=page[0].date_at, uid=page[0].uid)
        )
        rest = await StoredMailMessage.list_query_matches_by_date_at_and_uid_desc_over_limit(
            binding_id,
            q=token,
            folder="INBOX",
            limit=10,
            before_date=cursor_date,
            before_uid=cursor_uid,
        )
        assert [row.mail_message_id for row in rest] == [null_mail.mail_message_id]
    finally:
        _ = await StoredMailMessage.objects.filter(mailbox_binding_id=binding_id).delete()
