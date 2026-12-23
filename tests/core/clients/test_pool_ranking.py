"""Signed Free ranking against Redis, without a model request."""

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest

from core.ai.free_pool import (
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelRecord,
    sort_platform_free_records,
    sort_provider_free_records,
)
from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.clients.llm import pool_ranking
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.platform_pool import PoolCandidate
from core.clients.llm.pool_ranking import PoolEvidence, PoolRanking, evidence_key
from core.clients.llm.provider_runtime_status import LLMRuntimeStatusService
from core.clients.redis_client import RedisClient
from core.config.models import LLMConfig, OpenRouterProviderConfig, ServerConfig
from core.utils.time import utcnow


def _candidate(name: str, score: float, *, key: str | None = None) -> PoolCandidate:
    return PoolCandidate(
        provider="openrouter", model=name, pool_slot=0, automatic=True,
        source=PLATFORM_FREE_MODEL_SOURCE,
        record=PlatformFreeModelRecord("openrouter", name, score, 8192, (), ("text",), ("text",), max_tokens=512),
    ).with_connection(router_connection_id("openrouter", key or uuid4().hex), base_url="https://example.org/v1")


def test_aggregator_is_last_even_after_global_merge() -> None:
    aggregator = _candidate("openrouter/free", 99).record
    model = _candidate("specific", 1).record
    assert sort_platform_free_records([aggregator, model], max_candidates=0) == [model, aggregator]
    assert sort_provider_free_records([aggregator, model], max_candidates=1, include_provider_router_as_last=False) == [model]
    assert sort_provider_free_records([aggregator, model], max_candidates=1, include_provider_router_as_last=True) == [model, aggregator]
    assert not replace(aggregator, provider="other").aggregator


@pytest.fixture
def exact_sample_window(monkeypatch: pytest.MonkeyPatch) -> None:
    # These two tests need exactly 20 real observations. Exercise the production
    # deadline separately, without depending on scheduling delays on the test host.
    monkeypatch.setattr(pool_ranking, "_TIMEOUT", 2)


@pytest.mark.asyncio
@pytest.mark.usefixtures("exact_sample_window")
async def test_signed_ranking_respects_evidence_and_explicit_slots(platform_redis_client: RedisClient) -> None:
    redis = platform_redis_client
    ranking = PoolRanking(redis)
    fast_key = uuid4().hex
    first, fast = _candidate("first", 50), _candidate("fast", 50, key=fast_key)
    pinned = _candidate("pinned", 100).model_copy(update={"pool_slot": 2, "automatic": False})
    explicit = LLMCallConfig(provider="google", model="fixed")
    rows: list[LLMCallConfig] = [first, fast, explicit, pinned]
    op = uuid4().hex
    for _ in range(21):
        await ranking.observe(first, op, failed=True)
    raw = await redis.get(evidence_key(first))
    assert PoolEvidence.read(raw, int(utcnow().timestamp())) == PoolEvidence(1, 1)
    assert PoolEvidence.read(raw, int(utcnow().timestamp()) + 61) == PoolEvidence()
    for _ in range(20):
        await ranking.observe(fast, uuid4().hex, failed=False, ttft_ms=16)
    await ranking.rank(rows)
    assert rows == [first, fast, explicit, pinned]
    for _ in range(20):
        await ranking.observe(first, uuid4().hex, failed=False, ttft_ms=250)
    await ranking.rank(rows)
    assert rows == [fast, first, explicit, pinned]
    service = LLMRuntimeStatusService(
        redis, CandidateCooldownStore(redis),
        LLMConfig(openrouter=OpenRouterProviderConfig(api_key=fast_key, base_url="https://example.org/v1")),
        ServerConfig(),
    )
    statuses, _ = await service.collect_free_pool_runtime_status([("openrouter", "fast", True), ("openrouter", "first", True)])
    measured = statuses[("openrouter", "fast")]
    assert (measured.chat_health, measured.chat_samples, measured.chat_failures, measured.chat_p90_ms) == ("measured", 20, 0, 16)
    assert statuses[("openrouter", "first")].chat_samples == 0
    assert await redis.get(evidence_key(first.model_copy(update={"profile": 1}))) is None
    assert await redis.get(evidence_key(first.with_connection(router_connection_id("openrouter", "other")))) is None
    await ranking.observe(fast, uuid4().hex, failed=True)
    await ranking.observe(fast, uuid4().hex, failed=True)
    await ranking.rank(rows)
    assert rows[0] is fast
    await ranking.observe(fast, uuid4().hex, failed=True)
    await ranking.rank(rows)
    assert rows == [first, fast, explicit, pinned]
    assert await redis.set(evidence_key(first), "broken", ttl=5)
    rows[:2] = [fast, first]
    await ranking.rank(rows)
    assert rows == [first, fast, explicit, pinned]
    _ = await redis.delete(evidence_key(first), evidence_key(fast))


@pytest.mark.asyncio
async def test_slow_evidence_store_preserves_authored_order_and_cancels_io(
    platform_redis_client: RedisClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled: list[str] = []

    async def blocked(keys: list[str]) -> list[str | None]:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.extend(keys)
        raise AssertionError("the blocked read must be cancelled")

    monkeypatch.setattr(platform_redis_client, "get_batch", blocked)
    first, second = _candidate("first", 50), _candidate("second", 90)
    explicit = LLMCallConfig(provider="google", model="fixed")
    rows: list[LLMCallConfig] = [first, explicit, second]
    async with asyncio.timeout(2):
        await PoolRanking(platform_redis_client).rank(rows)
    assert rows == [first, explicit, second]
    assert cancelled == [evidence_key(first), evidence_key(second)]


@pytest.mark.asyncio
async def test_slow_evidence_write_is_cancelled_without_losing_the_response(
    platform_redis_client: RedisClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled = asyncio.Event()

    async def blocked(*_args: object) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    candidate = _candidate("slow-store", 50)
    monkeypatch.setattr(platform_redis_client, "eval", blocked)
    assert pool_ranking._TIMEOUT == 0.05
    async with asyncio.timeout(2):
        await PoolRanking(platform_redis_client).observe(candidate, uuid4().hex, failed=False, ttft_ms=25)
    assert cancelled.is_set()
    assert await platform_redis_client.get(evidence_key(candidate)) is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("exact_sample_window")
async def test_signed_free_filter_before_cap(platform_redis_client: RedisClient) -> None:
    first, second = _candidate("small", 80), _candidate("longer", 70)
    second = second.model_copy(update={"record": replace(second.record, max_tokens=2048)})
    store = CandidateCooldownStore(platform_redis_client)
    class SelectionClient(LLMClient):
        async def select(self, tokens: int) -> list[LLMCallConfig]:
            return await self._resolve_candidates(
                openai_messages=[], tools=None, response_format=None, extra_body=None,
                requested_output=tokens,
            )

    client = SelectionClient(
        model="small", llm_provider="openrouter", base_url=first.base_url, connection_id=first.connection_id, candidates=[first, second],
        cooldowns=store, max_candidates_total=1,
    )

    assert await client.select(512) == [first]
    assert await client.select(513) == [second]
    with pytest.raises(RuntimeError, match="no eligible"):
        _ = await client.select(2049)
    for _ in range(20):
        await store.ranking.observe(first, uuid4().hex, failed=True)
    assert await client.select(512) == [second]
    _ = await platform_redis_client.delete(evidence_key(first))
