"""Кэш favicon публичной SERP: Redis + per-domain inflight dedupe."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
from dataclasses import dataclass
from typing import Literal

import httpx2

from core.clients.redis_client import RedisClient
from core.http import get_httpx_client
from core.logging import get_logger
from core.types import parse_json_object

logger = get_logger(__name__)

FAVICON_CACHE_PREFIX = "public_search:favicon"
FAVICON_SUCCESS_TTL_SECONDS = 7 * 24 * 60 * 60
FAVICON_MISSING_TTL_SECONDS = 60 * 60
FAVICON_MAX_BYTES = 128 * 1024

FaviconCacheStatus = Literal["hit", "missing"]


@dataclass(frozen=True)
class PublicSearchFaviconCacheEntry:
    status: FaviconCacheStatus
    content: bytes = b""
    media_type: str = ""


class PublicSearchFaviconService:
    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client
        self._locks: dict[str, asyncio.Lock] = {}
        self._locks_guard: asyncio.Lock = asyncio.Lock()

    @staticmethod
    def _key(host: str) -> str:
        return f"{FAVICON_CACHE_PREFIX}:{host}"

    async def _lock_for(self, host: str) -> asyncio.Lock:
        async with self._locks_guard:
            lock = self._locks.get(host)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[host] = lock
            return lock

    def _release_lock(self, host: str, lock: asyncio.Lock) -> None:
        if self._locks.get(host) is lock:
            del self._locks[host]

    async def read_cached(self, host: str) -> PublicSearchFaviconCacheEntry | None:
        raw = await self._redis.get(self._key(host))
        if raw is None:
            return None
        try:
            payload = parse_json_object(raw, "public_search favicon cache")
            status = payload.get("status")
            if status == "missing":
                return PublicSearchFaviconCacheEntry(status="missing")
            if status != "hit":
                raise ValueError("favicon cache status must be hit or missing")
            media_type = payload.get("media_type")
            content_b64 = payload.get("content_b64")
            if not isinstance(media_type, str) or not media_type.startswith("image/"):
                raise ValueError("favicon cache media_type must be image/*")
            if not isinstance(content_b64, str) or content_b64 == "":
                raise ValueError("favicon cache content_b64 required")
            return PublicSearchFaviconCacheEntry(
                status="hit",
                content=base64.b64decode(content_b64.encode("ascii"), validate=True),
                media_type=media_type,
            )
        except (ValueError, TypeError, binascii.Error) as exc:
            logger.warning("public_search.favicon.cache_invalid", host=host, error=str(exc))
            _ = await self._redis.delete(self._key(host))
            return None

    async def _write_cache(self, host: str, entry: PublicSearchFaviconCacheEntry) -> None:
        if entry.status == "missing":
            payload = {"status": "missing"}
            ttl = FAVICON_MISSING_TTL_SECONDS
        else:
            payload = {
                "status": "hit",
                "media_type": entry.media_type,
                "content_b64": base64.b64encode(entry.content).decode("ascii"),
            }
            ttl = FAVICON_SUCCESS_TTL_SECONDS
        _ = await self._redis.setex(self._key(host), ttl, json.dumps(payload, separators=(",", ":")))

    async def _fetch_upstream(self, host: str) -> PublicSearchFaviconCacheEntry:
        favicon_url = f"https://{host}/favicon.ico"
        try:
            async with get_httpx_client(timeout=5.0, follow_redirects=True) as http_client:
                response = await http_client.get(favicon_url)
                if response.status_code >= 400:
                    return PublicSearchFaviconCacheEntry(status="missing")
                content_type = "image/x-icon"
                for header_name, header_value in response.headers.multi_items():
                    if header_name.lower() == "content-type" and header_value.strip():
                        content_type = header_value.strip()
                        break
                if not content_type.startswith("image/"):
                    return PublicSearchFaviconCacheEntry(status="missing")
                content = response.content
                if len(content) == 0 or len(content) > FAVICON_MAX_BYTES:
                    return PublicSearchFaviconCacheEntry(status="missing")
                return PublicSearchFaviconCacheEntry(status="hit", content=content, media_type=content_type)
        except (httpx2.HTTPError, OSError, RuntimeError) as exc:
            logger.info("public_search.favicon.upstream_failed", host=host, error=str(exc))
            return PublicSearchFaviconCacheEntry(status="missing")

    async def load(self, host: str) -> PublicSearchFaviconCacheEntry:
        """Вернуть favicon из кэша или upstream; одновременные запросы домена схлопываются."""
        cached = await self.read_cached(host)
        if cached is not None:
            return cached
        lock = await self._lock_for(host)
        async with lock:
            try:
                cached = await self.read_cached(host)
                if cached is not None:
                    return cached
                entry = await self._fetch_upstream(host)
                await self._write_cache(host, entry)
                return entry
            finally:
                self._release_lock(host, lock)
