"""Реальные конкурентные попытки для одного события и двух установок."""

import asyncio

import pytest

from apps.frontend.di import FrontendDi
from core.clients.redis_client import RedisClient
from core.push.delivery import PushReceipt
from core.push.message import PushOutcome
from tests.core.push.receipts import require_provider_acceptance

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.fixture
def redis(frontend_di: FrontendDi) -> RedisClient:
    return frontend_di.redis_client


@pytest.mark.parametrize("terminal", [PushOutcome.ACCEPTED, PushOutcome.SKIPPED, PushOutcome.EXPIRED])
async def test_competing_attempts(redis: RedisClient, unique_id: str, terminal: PushOutcome) -> None:
    receipt = PushReceipt(unique_id, "first")
    other = PushReceipt(unique_id, "second")
    try:
        claims = await asyncio.gather(*(receipt.claim(redis) for _ in range(8)))
        owner, = [token for token in claims if token is not None]
        assert await receipt.outcome(redis) is None
        independent = await other.claim(redis)
        assert independent
        await other.finish(redis, independent, PushOutcome.FAILED)
        assert await other.outcome(redis) is None
        retry = await other.claim(redis)
        assert retry and retry != independent
        await receipt.finish(redis, owner, terminal)
        assert await receipt.claim(redis) is None
        assert await receipt.outcome(redis) == terminal
        assert await other.outcome(redis) is None
        if terminal == PushOutcome.ACCEPTED:
            await require_provider_acceptance(redis, unique_id, "first", timeout=1)
        else:
            with pytest.raises(AssertionError, match=terminal.value):
                await require_provider_acceptance(redis, unique_id, "first", timeout=1)
    finally:
        _ = await redis.delete(receipt.key, other.key)


async def test_late_attempt_cannot_replace_new_owner(redis: RedisClient, unique_id: str) -> None:
    receipt = PushReceipt(unique_id, "install")
    try:
        expired_lease = await receipt.claim(redis)
        assert expired_lease
        assert await redis.eval("return redis.call('PEXPIRE', KEYS[1], 1)", 1, receipt.key) == 1
        async with asyncio.timeout(3):
            while (current := await receipt.claim(redis)) is None:
                await asyncio.sleep(.01)
        assert current != expired_lease
        with pytest.raises(RuntimeError, match="lease lost"):
            await receipt.finish(redis, expired_lease, PushOutcome.FAILED)
        assert await receipt.claim(redis) is None and await receipt.outcome(redis) is None
        await receipt.finish(redis, current, PushOutcome.ACCEPTED)
        for late in PushOutcome:
            with pytest.raises(RuntimeError, match="lease lost"):
                await receipt.finish(redis, expired_lease, late)
            assert await receipt.outcome(redis) == PushOutcome.ACCEPTED
    finally:
        _ = await redis.delete(receipt.key)
