"""TaskIQ: доставка платформенных уведомлений о сообщениях sync (notify_user, задел под мобильный push).

Без broker retry: повторная доставка может дублировать toast/пуш без отдельной идемпотентности по message_id.
"""

from __future__ import annotations

from apps.sync.di import Di
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.message import SyncMessage
from apps.sync.realtime.task_names import DELIVER_CHANNEL_MESSAGE_NOTIFICATION
from core.logging import get_logger
from core.realtime.presence import is_user_connected
from core.tasks import platform_task
from core.websocket.publisher import Notification, NotificationType, notify_user

logger = get_logger(__name__)


@platform_task(DELIVER_CHANNEL_MESSAGE_NOTIFICATION)
async def deliver_channel_message_notification(
    recipient_user_id: str,
    channel_id: str,
    message_id: str,
    sender_display_name: str,
    notification_title: str,
    body_preview: str,
    company_id: str,
    mention: bool,
    *, di: Di,
) -> None:
    """Повторно проверяет доступ и mute перед доставкой сообщения или упоминания."""
    if not await di.channel_access_service.can_view(channel_id, user_id=recipient_user_id):
        return
    message = await SyncMessage.by_message_id(message_id)
    if message is None or message.channel_id != channel_id or message.deleted_at is not None:
        return
    membership = await SyncChannelMember.find_membership(channel_id, recipient_user_id)
    if membership is not None and membership.notifications_muted:
        return
    if not mention:
        if membership is None:
            return
        if await is_user_connected(recipient_user_id, company_id=company_id):
            logger.debug("sync.notify.skipped.user.connected", user=recipient_user_id, channel=channel_id)
            return
    line = sender_display_name if message.edited_at else f"{sender_display_name}: {body_preview}".strip()
    if len(line) > 500:
        line = line[:499] + "…"

    await notify_user(
        recipient_user_id,
        Notification(
            type=NotificationType.MENTION if mention else NotificationType.SYNC_NEW_MESSAGE,
            title=notification_title,
            message=line,
            service="sync",
            priority="high" if mention else "normal",
            action_url=f"/sync/c/{channel_id}?message={message_id}",
            data={"channel_id": channel_id, "message_id": message_id},
        ),
        company_id=company_id,
    )
