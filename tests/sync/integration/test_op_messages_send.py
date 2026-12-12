"""op_messages_send — happy path + zero-fallback errors."""

from __future__ import annotations

import pytest

from apps.sync.models.messages import (
    MessageContentModel,
    MessageContentType,
    MessageCreate,
    TextPlainContent,
)
from apps.sync.realtime.operations import (
    MessagesSendPayload,
    op_messages_send,
)
from core.errors.boundary import PlatformAccessDeniedError
from core.models.identity_models import User
from tests.sync.integration._helpers import create_test_topic_channel


async def _setup_channel(op_user: User, sync_di, unique_id: str) -> str:
    return await create_test_topic_channel(op_user, sync_di, unique_id, name_suffix="msg")


@pytest.mark.asyncio
async def test_op_messages_send_happy_path(
    op_user: User,
    sync_di,
    op_context: None,
    unique_id: str,
) -> None:
    channel_id = await _setup_channel(op_user, sync_di, unique_id)
    body = MessageCreate(
        contents=[
            MessageContentModel(
                type=MessageContentType.TEXT_PLAIN,
                data=TextPlainContent(body=f"Hello {unique_id}", mentions=None),
                order=0,
            )
        ]
    )
    msg = await op_messages_send(
        MessagesSendPayload(channel_id=channel_id, body=body),
        user=op_user,
        di=sync_di,
    )
    assert msg.contents[0].data.body == f"Hello {unique_id}"
    assert msg.sender.user_id == op_user.user_id


@pytest.mark.asyncio
async def test_op_messages_send_forbidden_for_non_member(
    op_user: User,
    op_user2: User,
    sync_di,
    op_context: None,
    sync_auth_token_user2: str,
    unique_id: str,
) -> None:
    _ = sync_auth_token_user2
    channel_id = await _setup_channel(op_user, sync_di, unique_id)
    body = MessageCreate(
        contents=[
            MessageContentModel(
                type=MessageContentType.TEXT_PLAIN,
                data=TextPlainContent(body=f"x {unique_id}", mentions=None),
                order=0,
            )
        ]
    )
    # Канон: объектный denial — PlatformAccessDeniedError → forbidden на границе.
    with pytest.raises(PlatformAccessDeniedError):
        await op_messages_send(
            MessagesSendPayload(channel_id=channel_id, body=body),
            user=op_user2,
            di=sync_di,
        )
