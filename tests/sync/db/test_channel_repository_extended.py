"""Дополнительные сценарии ChannelRepository."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_member import SyncChannelMember


@pytest.mark.asyncio
async def test_list_by_namespace_and_list_for_user_with_namespace_filter(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    namespace = f"ns_{unique_id}_l"
    ch1 = f"{unique_id}_ch_1"
    ch2 = f"{unique_id}_ch_2"
    ch1_obj = SyncChannel(
        channel_id=ch1,
        company_id=company_id,
        namespace=namespace,
        channel_type="topic",
        name="a",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    ch2_obj = SyncChannel(
        channel_id=ch2,
        company_id=company_id,
        namespace=namespace,
        channel_type="topic",
        name="b",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch1_obj)
    _ = await SyncChannel.objects.create(instance=ch2_obj)
    alice = f"alice_{unique_id}"
    await SyncChannelMember.ensure_member(ch1, alice, company_id=company_id)
    await SyncChannelMember.ensure_member(ch2, alice, company_id=company_id)

    by_ns = await SyncChannel.list_by_name_in_namespace_asc(
        namespace, company_id=company_id, limit=100, offset=0
    )
    assert {c.channel_id for c in by_ns} == {ch1, ch2}

    for_user = await SyncChannel.list_member_channels_unified_by_type_and_name_asc(
        alice,
        namespace=namespace,
        company_ids=[company_id],
        active_company_id=company_id,
        limit=100,
        offset=0,
    )
    assert {c.channel_id for c in for_user} == {ch1, ch2}


@pytest.mark.asyncio
async def test_ensure_member_row_and_list_user_ids_explicit_company(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    ch_m = f"{unique_id}_ch_m"
    ch = SyncChannel(
        channel_id=ch_m,
        company_id=company_id,
        namespace="default",
        channel_type="group",
        name="g",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    bob = f"bob_{unique_id}"
    await SyncChannelMember.ensure_member(ch_m, bob, company_id=company_id)
    ids = await SyncChannelMember.list_unordered_user_ids(ch_m)
    assert ids == [bob]


@pytest.mark.asyncio
async def test_update_last_read_at_missing_member(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    ch_lr = f"{unique_id}_ch_lr"
    ch = SyncChannel(
        channel_id=ch_lr,
        company_id=company_id,
        namespace="default",
        channel_type="group",
        name="g",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    at = datetime.now(tz=UTC)
    with pytest.raises(ValueError, match="Channel member not found"):
        _ = await SyncChannelMember.update_last_read_at(ch_lr, "ghost", at, message_id="a")


@pytest.mark.asyncio
async def test_update_pinned_message_ids(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    ch_pin = f"{unique_id}_ch_pin"
    m1 = f"{unique_id}_m1"
    m2 = f"{unique_id}_m2"
    ch = SyncChannel(
        channel_id=ch_pin,
        company_id=company_id,
        namespace="default",
        channel_type="group",
        name="g",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    await SyncChannel.update_pinned_message_ids(ch_pin, [m1, m2])
    loaded = await SyncChannel.get(ch_pin)
    assert loaded is not None
    assert loaded.pinned_message_ids == [m1, m2]
    # запись по PK без компании: модель tenant не скоупит, доступ — FGA сервисного слоя
    await SyncChannel.update_pinned_message_ids(ch_pin, [m1])
    updated = await SyncChannel.get(ch_pin)
    assert updated is not None
    assert updated.pinned_message_ids == [m1]


@pytest.mark.asyncio
async def test_list_settings_user_ids(
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    ch_mem = f"{unique_id}_ch_mem"
    ch = SyncChannel(
        channel_id=ch_mem,
        company_id=company_id,
        namespace="default",
        channel_type="group",
        name="g",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=ch)
    user_a = f"a_{unique_id}"
    user_b = f"b_{unique_id}"
    await SyncChannelMember.ensure_member(ch_mem, user_a, company_id=company_id)
    await SyncChannelMember.ensure_member(ch_mem, user_b, company_id=company_id)
    ids = await SyncChannelMember.list_unordered_user_ids(ch_mem)
    assert set(ids) == {user_a, user_b}
