"""Strict provider acceptance shared by Calendar and scheduled flows."""

import asyncio

from core.clients.redis_client import RedisClient
from core.push.delivery import PushReceipt
from core.push.message import PushOutcome


async def require_provider_acceptance(
    redis: RedisClient, event_id: str, subscription_id: str, *, timeout: float,
) -> None:
    receipt = PushReceipt(event_id, subscription_id)
    async with asyncio.timeout(timeout):
        while (outcome := await receipt.outcome(redis)) is None:
            await asyncio.sleep(.1)
    assert outcome == PushOutcome.ACCEPTED, outcome
