"""Проекция персональных notify/* из platform:events на подписанные устройства."""

import time

from apps.realtime.models.platform_event_log import PlatformEventLog
from core.clients.redis_client import RedisClient
from core.events.contract import PlatformEvent
from core.push.delivery import deliver_push
from core.push.message import PUSH_LIFETIME_SECONDS, PushMessage
from core.types import require_json_object
from core.websocket.publisher import Notification


def personal_notification(event: PlatformEvent) -> Notification | None:
    if not event.type.startswith("notify/") or event.delivery is None or not event.delivery.user_ids:
        return None
    payload = require_json_object(event.payload, "notify payload")
    return Notification.model_validate({**payload, "type": payload["kind"]})


async def current_recipients(event: PlatformEvent, notification: Notification) -> set[str]:
    """Один порядок для первичной доставки, повтора потока и восстановления канала."""
    if event.delivery is None or not event.delivery.user_ids:
        raise ValueError("Personal notification requires recipients")
    visual = notification.presentation
    if visual is None or visual.timer_id is None:
        return set(event.delivery.user_ids)
    return await PlatformEventLog.timer_recipients_by_revision_desc(
        event_id=event.event_id, company_id=event.company_id,
        service=notification.service, timer_id=visual.timer_id,
    )


class PushConsumer:
    def __init__(self, redis: RedisClient) -> None:
        self._redis: RedisClient = redis

    async def handle_event(self, event: PlatformEvent) -> None:
        if time.time() * 1000 - event.meta.ts >= PUSH_LIFETIME_SECONDS * 1000:
            return
        notification = personal_notification(event)
        if notification is None:
            return
        failed = 0
        for user_id in await current_recipients(event, notification):
            message = PushMessage.from_notification(
                event.event_id, notification, company_id=event.company_id, recipient_id=user_id,
            )
            report = await deliver_push(user_id, message, redis=self._redis)
            failed += report.failed
        if failed:
            # Группа повторит событие. Успешные подписки уже имеют квитанции.
            raise RuntimeError(f"Push delivery incomplete for {failed} subscriptions")
