from __future__ import annotations

from apps.sync.models.messages import (
    MessageContentModel,
    MessageContentType,
    MessageCreate,
    TextPlainContent,
)
from apps.sync.realtime.operations import MessagesSendPayload, op_messages_send
from core.models.identity_models import User


async def send_text_message(op_user: User, sync_di, channel_id: str, text: str) -> str:
    msg = await op_messages_send(
        MessagesSendPayload(
            channel_id=channel_id,
            body=MessageCreate(
                contents=[
                    MessageContentModel(
                        type=MessageContentType.TEXT_PLAIN,
                        data=TextPlainContent(body=text, mentions=None),
                        order=0,
                    )
                ]
            ),
        ),
        user=op_user,
        di=sync_di,
    )
    return msg.message_id
