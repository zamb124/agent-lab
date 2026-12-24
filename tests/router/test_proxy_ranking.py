"""Redis-backed preference only, separate local pools, no external requests."""

import asyncio
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from uuid import uuid4

import pytest

from core.clients.redis_client import RedisClient, RedisOperationError
from core.config import ProxyConfig, get_settings
from core.http.egress_route_preference import EgressRoutePreference
from core.http.proxy_pool import SAMPLE_TTL, ProxyPool, ProxySample
from core.http.proxy_ranking import ProxyRanking
from core.http.router_egress import RouterEgress

ORIGIN = "https://provider.example/v1"
SLOW = "https://slow.example"
FAST = "https://fast.example"
ROUTES = [SLOW, FAST]


def replica(network: str, redis: RedisClient) -> RouterEgress:
    cfg = ProxyConfig()
    return RouterEgress(network, ProxyPool(), EgressRoutePreference(redis, cfg), policy=cfg.router)


def select_and_report_failure(network: str, redis_url: str) -> None:
    """A fresh interpreter must consume the first worker's ranking and return feedback."""
    async def run() -> None:
        redis = RedisClient(redis_url)
        try:
            worker = replica(network, redis)
            path, grant = await worker.select("https://PROVIDER.example:443/v2", ROUTES)
            assert grant["url"] == FAST
            await worker.observe(path, None, failed=True)
        finally:
            await redis.close()

    asyncio.run(run())


async def test_shared_rank_survives_replica_change(platform_redis_client: RedisClient) -> None:
    network = uuid4().hex
    a, b = (replica(network, platform_redis_client) for _ in range(2))
    first, second = await asyncio.gather(a.select(ORIGIN, ROUTES), b.select(ORIGIN, ROUTES))
    assert {str(first[1]["url"]), str(second[1]["url"])} == {SLOW, FAST}
    for path, grant in (first, second):
        await b.observe(path, 80_000 if grant["url"] == SLOW else 12_000, failed=False)
        assert path.proxy is not None
        key = ProxyRanking.key(path.pool_key, path.proxy)
        assert 0 < await platform_redis_client.ttl(key) <= SAMPLE_TTL
        assert ".example" not in key + str(await platform_redis_client.get(key))
    fresh = replica(network, platform_redis_client)
    assert (await fresh.select(ORIGIN, [SLOW]))[1]["url"] == SLOW
    assert (await fresh.select("https://provider.example:8443", ROUTES))[1]["url"] == SLOW
    assert (await replica(uuid4().hex, platform_redis_client).select(ORIGIN, ROUTES))[1]["url"] == SLOW
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as process:
        await asyncio.get_running_loop().run_in_executor(
            process, select_and_report_failure, network, get_settings().database.redis_url,
        )
        assert (await b.select(ORIGIN, ROUTES))[1]["url"] == SLOW
    assert (await b.select(ORIGIN, [FAST]))[1]["url"] == FAST
    with pytest.raises(ValueError, match="No permitted"):
        _ = await b.select(ORIGIN, [])


async def test_shared_expiry_recovery_and_invalid_samples(platform_redis_client: RedisClient) -> None:
    now = 1_000.0
    ranking = ProxyRanking(platform_redis_client, lambda: now)
    scope = uuid4().hex
    ids = ["a", "b"]
    assert await ranking.record(scope, "a", 0.08)
    assert await ranking.record(scope, "b", 0.01)
    assert await ranking.select(scope, ids) == "b"
    assert await ranking.record(scope, "b", None)
    assert await ranking.select(scope, ids) == "a"
    now += 6
    assert await ranking.select(scope, ids) == "b"
    assert await ranking.select(scope, ids) == "a"
    assert await ranking.record(scope, "b", 0.001)
    assert await ranking.select(scope, ids) == "b"
    now += SAMPLE_TTL
    assert await ranking.select(scope, ids) == "a"
    key = ranking.key(scope, "a")
    assert await platform_redis_client.set(key, "broken", ttl=10)
    assert await ranking.record(scope, "a", 0.02)
    raw = await platform_redis_client.get(key)
    assert raw and ProxySample.model_validate_json(raw).latency == 0.02
    assert not await platform_redis_client.compare_and_set(key, "broken", "old", ttl=5)
    assert await platform_redis_client.get(key) == raw


async def test_concurrent_measurements_compose(platform_redis_client: RedisClient) -> None:
    scope = uuid4().hex
    a, b = ProxyRanking(platform_redis_client), ProxyRanking(platform_redis_client)
    assert await a.record(scope, "route", 0.01)
    assert all(await asyncio.gather(a.record(scope, "route", 0.05), b.record(scope, "route", 0.05)))
    raw = await platform_redis_client.get(a.key(scope, "route"))
    assert raw and ProxySample.model_validate_json(raw).latency == pytest.approx(0.0275)


async def test_rank_outage_preserves_local_limits_and_feedback(
    platform_redis_client: RedisClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unavailable(*_args: object) -> None:
        raise RedisOperationError("unavailable")

    node = replica(uuid4().hex, platform_redis_client)
    monkeypatch.setattr(platform_redis_client, "get_batch", unavailable)
    monkeypatch.setattr(platform_redis_client, "get", unavailable)
    path, _ = await node.select(ORIGIN, ROUTES)
    await node.observe(path, None, failed=True)
    assert (await node.select(ORIGIN, ROUTES))[1]["url"] == FAST
    assert (await node.select(ORIGIN, [SLOW]))[1]["url"] == SLOW
    with pytest.raises(ValueError, match="No permitted"):
        _ = await node.select(ORIGIN, [])
