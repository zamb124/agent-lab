"""Redis-кэш и inflight-dedupe favicon публичной выдачи."""

from __future__ import annotations

import asyncio
from typing import final, override

import pytest

from apps.frontend.services.public_search_favicon_service import (
    FAVICON_CACHE_PREFIX,
    PublicSearchFaviconCacheEntry,
    PublicSearchFaviconService,
)
from core.clients.redis_client import RedisClient
from core.config import get_settings


@final
class _ScriptedPublicSearchFaviconService(PublicSearchFaviconService):
    def __init__(self, redis_client: RedisClient, upstream_entry: PublicSearchFaviconCacheEntry) -> None:
        super().__init__(redis_client)
        self.upstream_entry = upstream_entry
        self.upstream_calls = 0

    @override
    async def _fetch_upstream(self, host: str) -> PublicSearchFaviconCacheEntry:
        _ = host
        self.upstream_calls += 1
        await asyncio.sleep(0.02)
        return self.upstream_entry


async def _service(
    redis_client: RedisClient,
    upstream_entry: PublicSearchFaviconCacheEntry,
) -> _ScriptedPublicSearchFaviconService:
    return _ScriptedPublicSearchFaviconService(redis_client, upstream_entry)


@pytest.mark.asyncio
async def test_favicon_concurrent_load_hits_upstream_once_and_caches(unique_id: str) -> None:
    redis_client = RedisClient(get_settings().database.redis_url)
    await redis_client.connect()
    host = f"{unique_id.lower()}.example.com"
    key = f"{FAVICON_CACHE_PREFIX}:{host}"
    try:
        service = await _service(
            redis_client,
            PublicSearchFaviconCacheEntry(status="hit", content=b"icon-bytes", media_type="image/x-icon"),
        )

        entries = await asyncio.gather(*(service.load(host) for _ in range(12)))

        assert service.upstream_calls == 1
        assert {entry.content for entry in entries} == {b"icon-bytes"}
        cached = await service.read_cached(host)
        assert cached is not None
        assert cached.status == "hit"
        assert cached.content == b"icon-bytes"

        second = await _service(
            redis_client,
            PublicSearchFaviconCacheEntry(status="hit", content=b"new-icon", media_type="image/x-icon"),
        )
        entry = await second.load(host)
        assert second.upstream_calls == 0
        assert entry.content == b"icon-bytes"
    finally:
        _ = await redis_client.delete(key)
        await redis_client.close()


@pytest.mark.asyncio
async def test_favicon_missing_is_negative_cached(unique_id: str) -> None:
    redis_client = RedisClient(get_settings().database.redis_url)
    await redis_client.connect()
    host = f"missing-{unique_id.lower()}.example.com"
    key = f"{FAVICON_CACHE_PREFIX}:{host}"
    try:
        service = await _service(redis_client, PublicSearchFaviconCacheEntry(status="missing"))
        first = await service.load(host)
        second = await service.load(host)

        assert first.status == "missing"
        assert second.status == "missing"
        assert service.upstream_calls == 1
    finally:
        _ = await redis_client.delete(key)
        await redis_client.close()
