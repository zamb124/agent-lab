"""
Идемпотентность OnlyOffice callback: Redis SET NX на короткий TTL.
"""

from __future__ import annotations

import hashlib

from core.clients.redis_client import RedisClient

KEY_PREFIX = "office:oo_cb:"
TTL_SECONDS = 300


def callback_dedupe_redis_key(file_id: str, status: int, url: str) -> str:
    payload = f"{file_id}\n{status}\n{url}".encode()
    digest = hashlib.sha256(payload).hexdigest()
    return f"{KEY_PREFIX}{digest}"


class OnlyOfficeCallbackDedupe:
    """Первый приём callback OnlyOffice на (file_id, status, url); повтор в окне TTL — дубликат."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def try_claim(self, file_id: str, status: int, url: str) -> bool:
        """
        Возвращает:
            True — первый приём, продолжать загрузку и запись в S3.
            False — дубликат callback, вернуть OnlyOffice error=0 без повторной записи.
        """
        return await self._redis.set_nx(callback_dedupe_redis_key(file_id, status, url), "1", TTL_SECONDS)
