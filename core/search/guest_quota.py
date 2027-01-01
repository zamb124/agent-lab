"""One anonymous search reservation per run. Only Flows can spend it."""

from __future__ import annotations

import hashlib

from core.clients.redis_client import RedisClient
from core.search.public import PublicSearchMode

PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT = 20
PUBLIC_SEARCH_RESEARCH_QUOTA_COST = 5
PUBLIC_SEARCH_QUOTA_REDIS_PREFIX = "public_search:quota:client_day"

# Preserve already spent units. At most 20 sorted-set members per client,
# including retries. Redis owns the clock for both phases.
_RESERVE = """
local now = tonumber(redis.call('TIME')[1])
local used = tonumber(redis.call('GET', KEYS[1]) or '0')
local slot = ARGV[1]
local cost = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local limit = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
local pending = redis.call('ZCARD', KEYS[2])
if redis.call('EXISTS', KEYS[3]) == 1 then return -2 end
if not redis.call('ZSCORE', KEYS[2], slot .. ':1') then
    if used + pending + cost > limit then return -1 end
    pending = pending + cost
end
for i = 1, cost do
    redis.call('ZADD', KEYS[2], 'GT', now + ttl, slot .. ':' .. i)
end
redis.call('EXPIRE', KEYS[2], 86400)
redis.call('SET', KEYS[4], KEYS[1] .. '|' .. slot .. '|' .. cost, 'EX', ttl)
return limit - used - pending
"""

_COMMIT = """
local record = redis.call('GET', KEYS[1])
if not record then return 0 end
local bucket, slot, units = string.match(record, '^([^|]+)|([^|]+)|(%d+)$')
local pending = bucket .. ':pending'
local done = bucket .. ':done:' .. slot
local now = tonumber(redis.call('TIME')[1])
local cost = tonumber(units)
if redis.call('EXISTS', done) == 1 then return 0 end
for i = 1, cost do
    local expiry = redis.call('ZSCORE', pending, slot .. ':' .. i)
    if not expiry or tonumber(expiry) <= now then return 0 end
end
local used = redis.call('INCRBY', bucket, cost)
if used == cost then redis.call('EXPIRE', bucket, 86400) end
redis.call('SET', done, '1', 'EX', 86400)
for i = 1, cost do redis.call('ZREM', pending, slot .. ':' .. i) end
redis.call('DEL', KEYS[1])
return 1
"""


def _reservation(session_id: str) -> str:
    return f"public_search:reservation:{session_id}"


async def reserve_search(
    redis: RedisClient, *, client: str, mode: PublicSearchMode, session_id: str, run_id: str, ttl: int,
) -> int:
    if mode == "source":
        raise ValueError("Source descriptions have a separate limit")
    key = f"{PUBLIC_SEARCH_QUOTA_REDIS_PREFIX}:{client}"
    slot = hashlib.sha256(f"{mode}:{run_id}".encode()).hexdigest()
    cost = PUBLIC_SEARCH_RESEARCH_QUOTA_COST if mode == "research" else 1
    remaining = await redis.eval(
        _RESERVE, 4, key, key + ":pending", key + ":done:" + slot, _reservation(session_id),
        slot, str(cost), str(ttl), str(PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT),
    )
    if type(remaining) is not int or not -2 <= remaining < PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT:
        raise ValueError("Unexpected search quota response")
    return remaining


async def commit_search(redis: RedisClient, session_id: str) -> bool:
    claimed = await redis.eval(_COMMIT, 1, _reservation(session_id))
    if type(claimed) is not int or claimed not in (0, 1):
        raise ValueError("Unexpected search reservation response")
    return claimed == 1
