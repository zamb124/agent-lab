"""
Доставка офлайн-push: Web Push (VAPID), APNs (iOS) и FCM (Android) по типу подписки.
"""

from __future__ import annotations

from core.logging import get_logger
from core.push.channels import get_push_channels
from core.push.models import PushSubscription
from core.types import JsonObject

logger = get_logger(__name__)


def _is_apns_subscription(subscription: PushSubscription) -> bool:
    return subscription.endpoint.startswith("apns:")


def _is_fcm_subscription(subscription: PushSubscription) -> bool:
    return subscription.endpoint.startswith("fcm:")


async def deliver_offline_push(
    user_id: str,
    *,
    title: str,
    message: str,
    action_url: str | None,
    tag: str,
    priority: str,
    data: JsonObject,
) -> list[str]:
    channels = get_push_channels()
    if not channels.any_configured():
        return []

    subscriptions = await PushSubscription.list_by_last_used_at_desc(user_id)
    if not subscriptions:
        return []

    web_subs = [
        subscription
        for subscription in subscriptions
        if not _is_apns_subscription(subscription) and not _is_fcm_subscription(subscription)
    ]
    apns_subs = [
        subscription for subscription in subscriptions if _is_apns_subscription(subscription)
    ]
    fcm_subs = [
        subscription for subscription in subscriptions if _is_fcm_subscription(subscription)
    ]

    expired_endpoints: list[str] = []

    if web_subs and channels.web_push is not None:
        expired_endpoints.extend(
            await channels.web_push.send_to_user(
                subscriptions=web_subs,
                title=title,
                message=message,
                url=action_url,
                tag=tag,
                priority=priority,
                data=data,
            )
        )

    if apns_subs and channels.apns_push is not None:
        for subscription in apns_subs:
            token_hex = subscription.endpoint.removeprefix("apns:")
            delivered, drop = await channels.apns_push.send_alert(
                device_token_hex=token_hex,
                title=title,
                body=message,
                url=action_url,
                tag=tag,
                extra=data,
            )
            if not delivered and drop:
                expired_endpoints.append(subscription.endpoint)
            elif not delivered:
                logger.warning("push.apns.endpoint", endpoint=subscription.endpoint[:32])

    if fcm_subs and channels.fcm_push is not None:
        for subscription in fcm_subs:
            token = subscription.endpoint.removeprefix("fcm:")
            delivered, drop = await channels.fcm_push.send_alert(
                registration_token=token,
                title=title,
                body=message,
                url=action_url,
                tag=tag,
                extra=data,
            )
            if not delivered and drop:
                expired_endpoints.append(subscription.endpoint)
            elif not delivered:
                logger.warning("push.fcm.endpoint", endpoint=subscription.endpoint[:32])

    for endpoint in expired_endpoints:
        _ = await PushSubscription.delete_by_endpoint(endpoint)

    if expired_endpoints:
        logger.info("push.push", expired_endpoints_count=len(expired_endpoints))

    return expired_endpoints
