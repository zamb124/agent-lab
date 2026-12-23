"""Tests for RedisClient inventory read methods."""

from __future__ import annotations

import pytest

from core.clients.redis_client import RedisClient, RedisMemoryInfo


@pytest.mark.asyncio
async def test_dbsize_and_scan_all_keys(platform_redis_client: RedisClient, unique_id: str) -> None:
    key = f"inventory_test:{unique_id}:dbsize"
    await platform_redis_client.set(key, "value", ttl=60)

    dbsize_before = await platform_redis_client.dbsize()
    keys = await platform_redis_client.scan_all_keys()
    assert key in keys
    assert dbsize_before >= 1

    await platform_redis_client.delete(key)


@pytest.mark.asyncio
async def test_ttl_and_memory_usage(platform_redis_client: RedisClient, unique_id: str) -> None:
    ttl_key = f"inventory_test:{unique_id}:ttl"

    await platform_redis_client.set(ttl_key, "with_ttl", ttl=120)

    ttl_seconds = await platform_redis_client.ttl(ttl_key)
    assert ttl_seconds > 0

    memory_bytes = await platform_redis_client.memory_usage(ttl_key)
    assert memory_bytes is not None
    assert memory_bytes > 0

    await platform_redis_client.delete(ttl_key)


@pytest.mark.asyncio
async def test_xlen_stream(platform_redis_client: RedisClient, unique_id: str) -> None:
    stream_name = f"inventory_stream:{unique_id}"
    length = await platform_redis_client.xlen(stream_name)
    assert length == 0


@pytest.mark.asyncio
async def test_info_memory(platform_redis_client: RedisClient) -> None:
    memory_info = await platform_redis_client.info_memory()
    assert isinstance(memory_info, RedisMemoryInfo)
    assert memory_info.used_memory_bytes > 0
    assert memory_info.used_memory_rss_bytes > 0
