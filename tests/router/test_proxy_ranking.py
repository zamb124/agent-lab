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
            plan = await worker.plan("https://PROVIDER.example:443/v2", "proxy", ROUTES)
            assert plan.egress["url"] == FAST
            await worker.observe(plan.path, None, failed=True)
        finally:
            await redis.close()

    asyncio.run(run())


async def test_shared_rank_survives_replica_change(platform_redis_client: RedisClient) -> None:
    network = uuid4().hex
    a, b = (replica(network, platform_redis_client) for _ in range(2))
    first, second = await asyncio.gather(a.plan(ORIGIN, "proxy", ROUTES), b.plan(ORIGIN, "proxy", ROUTES))
    assert {str(first.egress["url"]), str(second.egress["url"])} == {SLOW, FAST}
    for plan in (first, second):
        path, grant = plan.path, plan.egress
        await b.observe(path, 80_000 if grant["url"] == SLOW else 12_000, failed=False)
        assert path.proxy is not None
        key = ProxyRanking.key(path.pool_key, path.proxy)
        assert 0 < await platform_redis_client.ttl(key) <= SAMPLE_TTL
        assert ".example" not in key + str(await platform_redis_client.get(key))
    fresh = replica(network, platform_redis_client)
    assert (await fresh.plan(ORIGIN, "proxy", [SLOW])).egress["url"] == SLOW
    assert (await fresh.plan("https://provider.example:8443", "proxy", ROUTES)).egress["url"] == SLOW
    assert (await replica(uuid4().hex, platform_redis_client).plan(ORIGIN, "proxy", ROUTES)).egress["url"] == SLOW
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as process:
        await asyncio.get_running_loop().run_in_executor(
            process, select_and_report_failure, network, get_settings().database.redis_url,
        )
        assert (await b.plan(ORIGIN, "proxy", ROUTES)).egress["url"] == SLOW
    assert (await b.plan(ORIGIN, "proxy", [FAST])).egress["url"] == FAST
    with pytest.raises(ValueError, match="No permitted"):
        _ = await b.plan(ORIGIN, "proxy", [])


async def test_shared_expiry_recovery_and_invalid_samples(platform_redis_client: RedisClient) -> None:
    now = 1_000.0
    ranking = ProxyRanking(platform_redis_client, lambda: now)
    scope = uuid4().hex
    ids = ["a", "b"]
    assert await ranking.record(scope, "a", 0.08)
    assert await ranking.record(scope, "b", 0.01)
    assert (await ranking.select(scope, ids))[0] == "b"
    assert await ranking.record(scope, "b", None)
    assert (await ranking.select(scope, ids))[0] == "a"
    now += 6
    assert (await ranking.select(scope, ids))[0] == "b"
    assert (await ranking.select(scope, ids))[0] == "a"
    assert await ranking.record(scope, "b", 0.001)
    assert (await ranking.select(scope, ids))[0] == "b"
    now += SAMPLE_TTL
    assert (await ranking.select(scope, ids))[0] == "a"
    key = ranking.key(scope, "a")
    assert await platform_redis_client.set(key, "broken", ttl=10)
    assert await ranking.record(scope, "a", 0.02)
    raw = await platform_redis_client.get(key)
    assert raw and ProxySample.model_validate_json(raw).latency == 0.02
    assert not await platform_redis_client.compare_and_set(key, "broken", "old", ttl=5)
    assert await platform_redis_client.get(key) == raw


@pytest.mark.parametrize("catalog", [False, True])
async def test_two_connections_share_one_ranking(
    platform_redis_client: RedisClient, monkeypatch: pytest.MonkeyPatch, catalog: bool,
) -> None:
    node = replica(uuid4().hex, platform_redis_client)
    batches: list[list[str]] = []
    read = platform_redis_client.get_batch

    async def counted(keys: list[str]) -> list[str | None]:
        batches.append(keys)
        return await read(keys)

    monkeypatch.setattr(platform_redis_client, "get_batch", counted)
    routes = [*ROUTES, "https://third.example", "https://FAST.example:443/"]
    route = await node.plan(
        ORIGIN, "direct_then_proxy" if catalog else "proxy", routes,
        catalog_provider="openai" if catalog else None, prebind=True,
    )
    keys, = batches
    assert len(set(keys)) == len(keys) == 3
    assert (await platform_redis_client.get(keys[0]) is None) == catalog
    assert await platform_redis_client.get(keys[1]) is None
    assert await platform_redis_client.get(keys[2]) is None
    first = {"kind": "proxy", "url": SLOW}
    second = {"kind": "proxy", "url": FAST}
    if catalog:
        assert route.egress == {"kind": "direct"}
        assert route.alternate == first and route.connect_backup == second
    else:
        assert route.egress == first and route.alternate == second
        assert route.connect_backup is None
    assert route.path.alternate_proxy and route.path.proxy != route.path.alternate_proxy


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
    for _ in range(2):
        standby = await node.plan(ORIGIN, "direct_then_proxy", ROUTES, prebind=True)
        assert standby.alternate == {"kind": "proxy", "url": SLOW}
    primary = await node.plan(ORIGIN, "proxy", ROUTES)
    assert primary.egress["url"] == SLOW
    await node.observe(primary.path, None, failed=True)
    assert (await node.plan(ORIGIN, "proxy", ROUTES)).egress["url"] == FAST
    assert (await node.plan(ORIGIN, "proxy", [SLOW])).egress["url"] == SLOW
    with pytest.raises(ValueError, match="No permitted"):
        _ = await node.plan(ORIGIN, "proxy", [])
