"""Текст импорта знаний в Redis процесса до забора воркером."""

from __future__ import annotations

from core.clients.redis_client import RedisClient

KEY_PREFIX = "networkle:knowledge_import:text:"
TTL_SECONDS = 86400 * 7


def _key(import_id: str) -> str:
    return KEY_PREFIX + import_id


class KnowledgeImportTextStore:
    """Inline-текст мастера импорта: пишет HTTP, читает и удаляет воркер."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def store(self, import_id: str, text: str) -> None:
        if not import_id or not import_id.strip():
            raise ValueError("import_id is required")
        ok = await self._redis.set(_key(import_id), text, ttl=TTL_SECONDS)
        if not ok:
            raise RuntimeError("Redis SET returned false")

    async def get(self, import_id: str) -> str:
        raw = await self._redis.get(_key(import_id))
        if raw is None:
            raise ValueError(f"Import text not found in Redis: {import_id}")
        return raw

    async def delete(self, import_id: str) -> None:
        _ = await self._redis.delete(_key(import_id))
