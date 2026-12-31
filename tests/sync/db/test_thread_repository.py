"""Тред Sync: порядок в канале."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.sync.models.channel import SyncChannel
from apps.sync.models.message import SyncMessage
from apps.sync.models.messages import MessageContentModel, MessageContentType, TextPlainContent
from apps.sync.models.thread_read import SyncThreadRead
from apps.sync.models.threads import SyncThread


@pytest.mark.asyncio
async def test_activity_orders_unread_by_individual_timestamps_then_ids(
    sync_database: None, company_id: str, unique_id: str,
) -> None:
    channel = f"activity_{unique_id}"
    thread = f"thread_{unique_id}"
    start = datetime(2026, 1, 1, tzinfo=UTC)
    _ = await SyncChannel.objects.create(instance=SyncChannel(
        channel_id=channel, company_id=company_id, namespace="default", channel_type="topic",
        name="activity", is_private=False, created_at=start, created_by_user_id="author",
    ))

    async def message(prefix: str, offset: int) -> SyncMessage:
        return await SyncMessage.create_with_contents(
            message_id=f"{prefix}_{unique_id}", company_id=company_id, channel_id=channel,
            thread_id=thread if offset else None, parent_message_id=None, sender_user_id="author",
            status="sent", sent_at=start + timedelta(seconds=offset),
            contents=[MessageContentModel(
                type=MessageContentType.TEXT_PLAIN, data=TextPlainContent(body=prefix), order=0,
            )],
        )

    root = await message("root", 0)
    _ = await SyncThread.objects.create(instance=SyncThread(
        thread_id=thread, company_id=company_id, channel_id=channel, root_message_id=root.message_id,
        title=None, created_at=start, created_by_user_id="author",
    ))
    second = await message("z", 1)
    first = await message("y", 1)
    latest = await message("a", 2)

    async def check(count: int, target: str | None) -> None:
        result = await SyncThreadRead.activity_by_priority_desc_sent_at_asc([thread], "viewer")
        summary = result[thread]
        assert summary.reply_count == 3 and summary.sent_at == latest.sent_at
        assert (summary.unread_count, summary.unread_message_id) == (count, target)

    await check(3, first.message_id)
    assert await SyncThreadRead.advance(thread, "viewer", first.message_id, first.sent_at)
    await check(2, second.message_id)
    assert await SyncThreadRead.advance(thread, "viewer", second.message_id, second.sent_at)
    await check(1, latest.message_id)
    assert await SyncThreadRead.advance(thread, "viewer", latest.message_id, latest.sent_at)
    await check(0, None)


@pytest.mark.asyncio
async def test_thread_list_by_channel_order(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = f"ch_tr_{unique_id}"
    ch = SyncChannel(
        channel_id=channel_id,
        company_id=company_id,
        namespace="default",
        channel_type="topic",
        name="t",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)

    t_old = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    t_new = datetime(2026, 1, 2, 10, 0, tzinfo=UTC)
    root_old = f"root_old_{unique_id}"
    root_new = f"root_new_{unique_id}"
    thr_old = f"thr_old_{unique_id}"
    thr_new = f"thr_new_{unique_id}"

    _ = await SyncMessage.create_with_contents(
        message_id=root_old,
        company_id=company_id,
        channel_id=channel_id,
        thread_id=None,
        parent_message_id=None,
        sender_user_id="u1",
        status="sent",
        sent_at=t_old,
        contents=[
            MessageContentModel(
                type=MessageContentType.TEXT_PLAIN,
                data=TextPlainContent(body="a"),
                order=0,
            ),
        ],
    )
    _ = await SyncMessage.create_with_contents(
        message_id=root_new,
        company_id=company_id,
        channel_id=channel_id,
        thread_id=None,
        parent_message_id=None,
        sender_user_id="u1",
        status="sent",
        sent_at=t_new,
        contents=[
            MessageContentModel(
                type=MessageContentType.TEXT_PLAIN,
                data=TextPlainContent(body="b"),
                order=0,
            ),
        ],
    )

    thread_old = SyncThread(
        thread_id=thr_old,
        company_id=company_id,
        channel_id=channel_id,
        root_message_id=root_old,
        title=None,
        created_at=t_old,
        created_by_user_id="u1",
    )
    thread_new = SyncThread(
        thread_id=thr_new,
        company_id=company_id,
        channel_id=channel_id,
        root_message_id=root_new,
        title=None,
        created_at=t_new,
        created_by_user_id="u1",
    )
    _ = await SyncThread.objects.create(instance=thread_old)
    _ = await SyncThread.objects.create(instance=thread_new)

    rows = await SyncThread.list_in_channel_by_created_at_desc(
        channel_id,
        limit=100,
        offset=0,
    )
    assert [r.thread_id for r in rows] == [thr_new, thr_old]


@pytest.mark.asyncio
async def test_thread_list_empty_channel(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    empty_id = f"ch_empty_{unique_id}"
    ch = SyncChannel(
        channel_id=empty_id,
        company_id=company_id,
        namespace="default",
        channel_type="topic",
        name="e",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    rows = await SyncThread.list_in_channel_by_created_at_desc(
        empty_id,
        limit=100,
        offset=0,
    )
    assert rows == []
