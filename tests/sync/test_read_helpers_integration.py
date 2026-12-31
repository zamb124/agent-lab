"""Интеграционные тесты channel_read_helpers и message_read_helpers."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.sync.channel_read_helpers import channel_read_from_entity
from apps.sync.message_read_helpers import message_read_from_entity
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.common import UserBrief
from apps.sync.models.lane_preview import ChannelLaneSummary
from apps.sync.models.messages import (
    MessageContentModel,
    MessageContentType,
    MessageRead,
    TextPlainContent,
)
from apps.sync.sender_display import resolve_user_brief, sender_brief_for_message
from core.identity.flow_employee import deactivate_flow_employee, ensure_flow_employee
from core.models.identity_models import User


@pytest.mark.asyncio
async def test_channel_read_direct_peer_without_user_repo(
    sync_database: None,
    company_id: str,
    unique_id: str,
    sync_di,
) -> None:
    channel_access = sync_di.channel_access_service
    ch_dir = f"{unique_id}_ch_dir"
    ch = SyncChannel(
        channel_id=ch_dir,
        company_id=company_id,
        namespace="default",
        channel_type="direct",
        name=None,
        is_private=True,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="alice",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    await SyncChannelMember.ensure_member(ch_dir, "alice", company_id=company_id)
    await SyncChannelMember.ensure_member(ch_dir, "bob", company_id=company_id)
    await channel_access.sync_channel_created(
        ch_dir,
        company_id=company_id,
        owner_user_id="alice",
        member_user_ids=["bob"],
    )

    read = await channel_read_from_entity(
        ch,
        viewer_user_id="alice",
        channel_access=channel_access,
        resolve_user=False,
    )
    assert read.peer is not None
    assert read.peer.user_id == "bob"
    assert read.peer.display_name == "bob"


@pytest.mark.asyncio
async def test_channel_read_direct_peer_with_user_repository(
    sync_database: None,
    company_id: str,
    unique_id: str,
    sync_di,
) -> None:
    channel_access = sync_di.channel_access_service
    peer_id = f"sync_peer_{company_id}"
    await User.set(
        User(
            user_id=peer_id,
            name="Peer Display Name",
            emails=[f"{peer_id}@test.local"],
            companies={company_id: ["member"]},
            active_company_id=company_id,
        )
    )
    ch_dir2 = f"{unique_id}_ch_dir2"
    ch = SyncChannel(
        channel_id=ch_dir2,
        company_id=company_id,
        namespace="default",
        channel_type="direct",
        name=None,
        is_private=True,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="viewer_x",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    await SyncChannelMember.ensure_member(ch_dir2, "viewer_x", company_id=company_id)
    await SyncChannelMember.ensure_member(ch_dir2, peer_id, company_id=company_id)
    await channel_access.sync_channel_created(
        ch_dir2,
        company_id=company_id,
        owner_user_id="viewer_x",
        member_user_ids=[peer_id],
    )

    read = await channel_read_from_entity(
        ch,
        viewer_user_id="viewer_x",
        channel_access=channel_access,
        resolve_user=True,
    )
    assert read.peer is not None
    assert read.peer.user_id == peer_id
    assert read.peer.display_name == "Peer Display Name"
    assert not read.peer.is_flow_employee


@pytest.mark.asyncio
async def test_flow_employee_identity_in_peer_sender_and_directory(
    sync_auth_token: str, sync_user_id: str, company_id: str, unique_id: str, sync_di,
) -> None:
    flow_id = f"chat_profile_{unique_id}"
    avatar = "https://example.com/portrait.jpg"
    employee = await ensure_flow_employee(
        sync_di.authz_service,
        company_id=company_id,
        flow_id=flow_id,
        name="Lara",
        roles=["member"],
        curator_user_ids=[sync_user_id],
        avatar_url=avatar,
    )
    try:
        peer = await resolve_user_brief(employee.user_id, resolve_user=True)
        assert peer.is_flow_employee and peer.avatar_url == avatar
        assert await sender_brief_for_message(employee.user_id, resolve_user=True) == peer
        members = await sync_di.channel_service.list_company_members_by_name_asc(
            company_id=company_id, user_id=sync_user_id, limit=100, offset=0
        )
        member = next(item for item in members.items if item.user_id == employee.user_id)
        assert member.is_flow_employee and member.avatar_url == avatar
    finally:
        await deactivate_flow_employee(
            sync_di.authz_service, flow_id=flow_id, company_id=company_id
        )
        _ = await User.delete_by_id(employee.user_id)


@pytest.mark.asyncio
async def test_channel_read_topic_no_peer_lane_summary(
    sync_database: None,
    company_id: str,
    unique_id: str,
    sync_di,
) -> None:
    channel_access = sync_di.channel_access_service
    ch_top = f"{unique_id}_ch_top"
    ch = SyncChannel(
        channel_id=ch_top,
        company_id=company_id,
        namespace="default",
        channel_type="topic",
        name="General",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    await SyncChannelMember.ensure_member(ch_top, "u1", company_id=company_id)
    await channel_access.sync_channel_created(
        ch_top,
        company_id=company_id,
        owner_user_id="u1",
        member_user_ids=[],
    )
    summ = ChannelLaneSummary(
        unread_count=3,
        last_message_preview="hi",
        last_message_at=datetime.now(tz=UTC),
    )
    read = await channel_read_from_entity(
        ch,
        viewer_user_id="u1",
        channel_access=channel_access,
        resolve_user=False,
        lane_summary=summ,
    )
    assert read.peer is None
    assert read.unread_count == 3
    assert read.last_message_preview == "hi"


def test_message_read_from_entity_builds_read() -> None:
    from apps.sync.models.message import SyncMessage

    m = SyncMessage(
        message_id="m1",
        company_id="c1",
        channel_id="ch1",
        thread_id=None,
        parent_message_id=None,
        sender_user_id="sender1",
        status="sent",
        sent_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        reactions=[{"user_id": "u1", "emoji": "ok", "created_at": "2026-01-01T12:00:00+00:00"}],
    )
    contents = [
        MessageContentModel(
            type=MessageContentType.TEXT_PLAIN,
            data=TextPlainContent(body="hello"),
            order=0,
        ),
    ]
    sender = UserBrief(user_id="sender1", display_name="Sender", avatar_url=None)
    out: MessageRead = message_read_from_entity(m=m, contents=contents, sender=sender)
    assert out.message_id == "m1"
    assert out.sender.display_name == "Sender"
    assert len(out.contents) == 1
    assert len(out.reactions) == 1
    assert out.reactions[0].emoji == "ok"
    assert out.mentioned_user_ids is None


def test_message_read_mentions_surface() -> None:
    from apps.sync.models.message import SyncMessage

    m = SyncMessage(
        message_id="m2",
        company_id="c1",
        channel_id="ch1",
        thread_id=None,
        parent_message_id=None,
        sender_user_id="sender1",
        status="sent",
        sent_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        reactions=[],
    )
    uid = "00000000-0000-4000-8000-000000000099"
    contents = [
        MessageContentModel(
            type=MessageContentType.TEXT_PLAIN,
            data=TextPlainContent(body=f"@{uid}", mentions=[uid]),
            order=0,
        ),
    ]
    sender = UserBrief(user_id="sender1", display_name="Sender", avatar_url=None)
    out: MessageRead = message_read_from_entity(m=m, contents=contents, sender=sender)
    assert out.mentioned_user_ids == [uid]
