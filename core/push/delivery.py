"""Единая доставка на установки пользователя для notify/* и проверки из API."""

import asyncio
from collections import Counter
from dataclasses import dataclass

from core.clients.redis_client import RedisClient
from core.logging import get_logger
from core.push.channels import PushChannels, get_push_channels
from core.push.message import PUSH_LIFETIME_SECONDS, PushMessage, PushOutcome
from core.push.models import PushSubscription

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PushReport:
    accepted: int = 0
    expired: int = 0
    failed: int = 0
    skipped: int = 0


async def _send(
    channels: PushChannels, subscription: PushSubscription, message: PushMessage
) -> PushOutcome:
    if message.ttl() == 0:
        return PushOutcome.SKIPPED
    scheme = subscription.endpoint.partition(":")[0]
    channel = channels.channel_for(subscription)
    if channel is None:
        return PushOutcome.SKIPPED
    try:
        result = await channel.send(subscription, message)
        if result == PushOutcome.EXPIRED:
            _ = await subscription.delete_if_unchanged()
        return result
    except Exception as exc:
        # Граница внешнего провайдера. Текст исключения может содержать токен.
        logger.error(
            "push.delivery.failed",
            transport=scheme,
            event_id=message.event_id,
            error_type=type(exc).__name__,
        )
        return PushOutcome.FAILED


def delivery_receipt_key(event_id: str, subscription_id: str) -> str:
    return f"push:delivery:{event_id}:{subscription_id}"


async def _deliver_once(
    channels: PushChannels,
    subscription: PushSubscription,
    message: PushMessage,
    redis: RedisClient | None,
) -> PushOutcome:
    if redis is None:
        return await _send(channels, subscription, message)

    # Короткая аренда переживает одновременный XAUTOCLAIM, но не блокирует
    # повтор после падения процесса. Подтверждение хранится весь срок события.
    key = delivery_receipt_key(message.event_id, subscription.push_subscription_id)
    if not await redis.set_nx(key, "sending", ttl_seconds=60):
        return PushOutcome.SKIPPED if await redis.get(key) == "done" else PushOutcome.FAILED
    result = await _send(channels, subscription, message)
    if result == PushOutcome.FAILED:
        _ = await redis.delete(key)
    elif not await redis.set(key, "done", ttl=PUSH_LIFETIME_SECONDS):
        raise RuntimeError("push delivery receipt unavailable")
    return result


async def deliver_push(
    user_id: str, message: PushMessage, *, redis: RedisClient | None = None
) -> PushReport:
    channels = get_push_channels()
    if not channels.any_configured():
        return PushReport()
    subscriptions = await PushSubscription.list_by_last_used_at_desc(user_id)
    counts: Counter[PushOutcome] = Counter()
    if channels.catalog is not None:
        available = [sub for sub in subscriptions if channels.channel_for(sub) is not None]
        selected = channels.catalog.select(message, available, channels.legacy_product)
        counts[PushOutcome.SKIPPED] = len(subscriptions) - len(selected)
        subscriptions = selected
    for start in range(0, len(subscriptions), 8):
        counts.update(await asyncio.gather(*(
            _deliver_once(channels, sub, message, redis) for sub in subscriptions[start:start + 8]
        )))
    return PushReport(
        accepted=counts[PushOutcome.ACCEPTED],
        expired=counts[PushOutcome.EXPIRED],
        failed=counts[PushOutcome.FAILED],
        skipped=counts[PushOutcome.SKIPPED],
    )
