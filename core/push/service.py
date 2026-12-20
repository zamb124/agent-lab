"""
Web Push Service для отправки push-уведомлений
"""
import asyncio
import json
from typing import TypeAlias

from pywebpush import WebPushException, webpush

from core.logging import get_logger
from core.platform_brand.resolver import resolve_context_host, resolve_vapid_email
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription

logger = get_logger(__name__)

WebPushKeys: TypeAlias = dict[str, str | bytes]
WebPushSubscriptionInfo: TypeAlias = dict[str, str | bytes | WebPushKeys]


class WebPushService:
    """Сервис отправки Web Push уведомлений"""

    def __init__(
        self,
        vapid_private_key: str,
        vapid_public_key: str,
        vapid_email: str,
    ) -> None:
        if vapid_private_key.strip() == "" or vapid_public_key.strip() == "":
            raise ValueError("WebPushService requires vapid_private_key and vapid_public_key")
        if vapid_email.strip() == "":
            raise ValueError("WebPushService requires vapid_email")
        self.vapid_private_key: str = vapid_private_key
        self.vapid_public_key: str = vapid_public_key
        self.vapid_claims: dict[str, str | int] = {"sub": f"mailto:{vapid_email}"}

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushOutcome:
        keys: WebPushKeys = {
            "p256dh": subscription.keys["p256dh"],
            "auth": subscription.keys["auth"],
        }
        info: WebPushSubscriptionInfo = {"endpoint": subscription.endpoint, "keys": keys}
        email = resolve_vapid_email(resolve_context_host())
        claims: dict[str, str | int] = {"sub": f"mailto:{email}"}
        try:
            _ = await asyncio.to_thread(
                webpush,
                subscription_info=info,
                data=json.dumps(message.web_payload(), ensure_ascii=False),
                vapid_private_key=self.vapid_private_key,
                vapid_claims=claims,
                timeout=10,
                ttl=message.ttl(),
            )
        except WebPushException as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in (404, 410):
                return PushOutcome.EXPIRED
            logger.warning("push.web.failed", status=status)
            return PushOutcome.FAILED
        return PushOutcome.ACCEPTED
