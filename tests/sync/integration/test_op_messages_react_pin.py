"""op_messages_react / op_messages_pin."""

from __future__ import annotations

import asyncio

import pytest

from apps.sync.models.channels import ChannelCreate, ChannelType
from apps.sync.models.message import SyncMessage
from apps.sync.models.messages import (
    MessageContentModel,
    MessageContentType,
    MessageCreate,
    TextPlainContent,
)
from apps.sync.realtime.operations import (
    MessagesPinPayload,
    MessagesReactPayload,
    MessagesSendPayload,
    op_channels_create,
    op_messages_pin,
    op_messages_react,
    op_messages_send,
)
from core.models.identity_models import User
from core.utils.time import utcnow
from tests.sync.integration._helpers import seed_test_namespace


async def _setup_message(op_user: User, sync_di, unique_id: str) -> tuple[str, str]:
    namespace = await seed_test_namespace(op_user, sync_di, unique_id, suffix="rp")
    ch = await op_channels_create(
        ChannelCreate(
            type=ChannelType.TOPIC,
            name=f"RPCh {unique_id}",
            namespace=namespace,
            is_private=False,
        ),
        user=op_user,
        di=sync_di,
    )
    msg = await op_messages_send(
        MessagesSendPayload(
            channel_id=ch.channel_id,
            body=MessageCreate(
                contents=[
                    MessageContentModel(
                        type=MessageContentType.TEXT_PLAIN,
                        data=TextPlainContent(body=f"hi {unique_id}", mentions=None),
                        order=0,
                    )
                ]
            ),
        ),
        user=op_user,
        di=sync_di,
    )
    return ch.channel_id, msg.message_id


@pytest.mark.asyncio
async def test_op_messages_react_toggle(
    op_user: User,
    sync_di,
    op_context: None,
    unique_id: str,
) -> None:
    channel_id, message_id = await _setup_message(op_user, sync_di, unique_id)
    # Set reaction
    after_set = await op_messages_react(
        MessagesReactPayload(channel_id=channel_id, message_id=message_id, emoji=":fire:"),
        user=op_user,
        di=sync_di,
    )
    assert any(r.emoji == ":fire:" for r in after_set.reactions)
    # Remove (emoji=None)
    after_remove = await op_messages_react(
        MessagesReactPayload(channel_id=channel_id, message_id=message_id, emoji=None),
        user=op_user,
        di=sync_di,
    )
    user_reactions = [r for r in after_remove.reactions if r.user_id == op_user.user_id]
    assert user_reactions == []
    voters = {f"member-{i}" for i in range(6)}
    _ = await asyncio.gather(*(SyncMessage.set_reaction(message_id, uid, "👍", utcnow()) for uid in voters))
    remaining = await SyncMessage.set_reaction(message_id, "member-2", None, utcnow())
    assert {r.user_id for r in remaining} == voters - {"member-2"}


@pytest.mark.asyncio
async def test_op_messages_pin_owner_only(
    op_user: User,
    sync_di,
    op_context: None,
    unique_id: str,
    platform_events_listener,
) -> None:
    channel_id, message_id = await _setup_message(op_user, sync_di, unique_id)
    pinned_channel = await op_messages_pin(
        MessagesPinPayload(channel_id=channel_id, message_id=message_id, action="add"),
        user=op_user,
        di=sync_di,
    )
    assert message_id in pinned_channel.pinned_message_ids
    assert pinned_channel.owner_company_name
    notices = await platform_events_listener(
        "sync/channel/pins_changed", op_user.user_id, 10.0,
        match=lambda body: body.get("channel_id") == channel_id,
    )
    assert [notice["payload"] for notice in notices] == [
        {"channel_id": channel_id, "pinned_message_ids": [message_id]},
    ]

    unpinned = await op_messages_pin(
        MessagesPinPayload(channel_id=channel_id, message_id=message_id, action="remove"),
        user=op_user,
        di=sync_di,
    )
    assert message_id not in unpinned.pinned_message_ids
