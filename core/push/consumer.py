"""Проекция персональных notify/* из platform:events на подписанные устройства."""

import time

from core.clients.redis_client import RedisClient
from core.events.contract import PlatformEvent
from core.push.delivery import deliver_push
from core.push.message import PUSH_LIFETIME_SECONDS, PushMessage
from core.types import require_json_object
from core.websocket.publisher import Notification


class PushConsumer:
    def __init__(self, redis: RedisClient) -> None:
        self._redis: RedisClient = redis

    async def handle_event(self, event: PlatformEvent) -> None:
        if not event.type.startswith("notify/"):
            return
        if event.delivery is None or event.delivery.user_ids is None:
            return
        if time.time() * 1000 - event.meta.ts >= PUSH_LIFETIME_SECONDS * 1000:
            return

        payload = require_json_object(event.payload, "notify payload")
        notification = Notification.model_validate({**payload, "type": payload["kind"]})
        failed = 0
        for user_id in dict.fromkeys(event.delivery.user_ids):
            message = PushMessage.from_notification(
                event.event_id, notification, company_id=event.company_id, recipient_id=user_id,
            )
            report = await deliver_push(user_id, message, redis=self._redis)
            failed += report.failed
        if failed:
            # Группа повторит событие. Успешные подписки уже имеют квитанции.
            raise RuntimeError(f"Push delivery incomplete for {failed} subscriptions")
