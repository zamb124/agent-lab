"""One editing room per current Files revision, shared by all Office workers."""

from __future__ import annotations

from uuid import uuid4

from core.clients.redis_client import RedisClient

# Longer than the editor callback lifetime. Each join and checkpoint renews it.
_ROOM_TTL = 86400

_JOIN = """
local room = redis.call('HMGET', KEYS[1], 'key', 'checksum')
if room[1] and room[2] == ARGV[1] then
    redis.call('EXPIRE', KEYS[1], ARGV[3])
    return room[1]
end
redis.call('HSET', KEYS[1], 'key', ARGV[2], 'checksum', ARGV[1])
redis.call('EXPIRE', KEYS[1], ARGV[3])
return ARGV[2]
"""

_CHECKPOINT = """
if redis.call('HGET', KEYS[1], 'key') ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[1], 'checksum', ARGV[2])
redis.call('EXPIRE', KEYS[1], ARGV[3])
return 1
"""

_LEAVE = """
if redis.call('HGET', KEYS[1], 'key') ~= ARGV[1] then return 0 end
return redis.call('DEL', KEYS[1])
"""


class OnlyOfficeSessions:
    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    @staticmethod
    def _room(file_id: str) -> str:
        return f"office:edit:{file_id}"

    async def join(self, file_id: str, checksum: str | None) -> str:
        key = await self._redis.eval(
            _JOIN, 1, self._room(file_id), checksum or "", uuid4().hex, _ROOM_TTL
        )
        if not isinstance(key, str) or not key:
            raise RuntimeError("OnlyOffice room key unavailable")
        return key

    async def current(self, file_id: str, key: str, checksum: str | None) -> bool:
        values = await self._redis.eval(
            "return redis.call('HMGET', KEYS[1], 'key', 'checksum')", 1, self._room(file_id)
        )
        return values == [key, checksum or ""]

    async def checkpoint(self, file_id: str, key: str, checksum: str) -> None:
        updated = await self._redis.eval(
            _CHECKPOINT, 1, self._room(file_id), key, checksum, _ROOM_TTL
        )
        if updated != 1:
            raise RuntimeError("OnlyOffice room changed during checkpoint")

    async def finish(self, file_id: str, key: str) -> None:
        _ = await self._redis.eval(_LEAVE, 1, self._room(file_id), key)
