"""Единая доставка на установки пользователя для notify/* и проверки из API."""

import asyncio
from collections import Counter
from dataclasses import dataclass
from uuid import uuid4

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


@dataclass(frozen=True, slots=True)
class PushReceipt:
    """Одна установка и одно событие. Только владелец аренды завершает попытку."""

    event_id: str
    subscription_id: str

    @property
    def key(self) -> str:
        return f"push:delivery:{self.event_id}:{self.subscription_id}"

    async def claim(self, redis: RedisClient) -> str | None:
        lease = uuid4().hex
        return lease if await redis.set_nx(self.key, f"sending:{lease}", ttl_seconds=60) else None

    async def outcome(self, redis: RedisClient) -> PushOutcome | None:
        value = await redis.get(self.key)
        if value is None or value.startswith("sending:"):
            return None
        return PushOutcome(value)

    async def finish(self, redis: RedisClient, lease: str, result: PushOutcome) -> None:
        # После истечения аренды поздний ответ не вправе стереть результат нового владельца.
        changed = await redis.eval(
            """
            if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
            if ARGV[2] == ARGV[3] then return redis.call('DEL', KEYS[1]) end
            redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[4])
            return 1
            """,
            1, self.key, f"sending:{lease}", result.value, PushOutcome.FAILED.value, PUSH_LIFETIME_SECONDS,
        )
        if changed != 1:
            raise RuntimeError("push delivery lease lost")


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
    receipt = PushReceipt(message.event_id, subscription.push_subscription_id)
    lease = await receipt.claim(redis)
    if lease is None:
        return PushOutcome.SKIPPED if await receipt.outcome(redis) is not None else PushOutcome.FAILED
    result = await _send(channels, subscription, message)
    await receipt.finish(redis, lease, result)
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
