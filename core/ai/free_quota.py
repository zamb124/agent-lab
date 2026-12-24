"""Atomic admission across Free models, connections and Router replicas."""

from __future__ import annotations

from hashlib import sha256

from core.clients.redis_client import RedisClient, RedisOperationError
from core.config.models import FreeProviderQuota

FREE_QUOTA_PREFIX = "llm:free:quota"


class FreeQuotaExceeded(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after: int = retry_after
        super().__init__("free_quota_exceeded")


# The account and project belong to one Redis cluster slot. No partial debit
# when one limit rejects the request. A read never consumes a request.
_ADMIT = """
local time = redis.call('TIME')
local now = time[1] * 1000 + math.floor(time[2] / 1000)
local wait = 0
local function check(key, window, limit)
    local count = redis.call('ZCOUNT', key, '(' .. (now-window), '+inf')
    if count >= limit then
        local last = redis.call('ZREVRANGE', key, limit-1, limit-1, 'WITHSCORES')
        wait = math.max(wait, tonumber(last[2]) + window - now)
    end
end
check(KEYS[1], 60000, tonumber(ARGV[1]))
check(KEYS[1], 86400000, tonumber(ARGV[2]))
if #KEYS == 2 then check(KEYS[2], 60000, tonumber(ARGV[3])) end
if wait > 0 then return math.ceil(wait / 1000) end
if ARGV[4] ~= '' then
    for i, key in ipairs(KEYS) do
        local ttl = i == 1 and 86400000 or 60000
        redis.call('ZREMRANGEBYSCORE', key, '-inf', now-ttl)
        redis.call('ZADD', key, now, ARGV[4])
        redis.call('PEXPIRE', key, ttl)
    end
end
return 0
"""


async def free_quota_wait(
    redis: RedisClient, provider: str, quota: FreeProviderQuota, *,
    project: tuple[str, str] | None = None, operation_id: str | None = None,
) -> int:
    """A missing operation is an observation. Only a fresh admission reserves."""
    account = f"{FREE_QUOTA_PREFIX}:{{{provider}}}"
    keys = [account]
    if project is not None:
        digest = sha256("\0".join(project).encode()).hexdigest()
        keys.append(f"{account}:{digest}")
    elif operation_id is not None:
        raise ValueError("Missing Free project")
    result = await redis.eval(
        _ADMIT, len(keys), *keys, quota.requests_per_minute, quota.requests_per_day,
        quota.project_requests_per_minute, operation_id or "",
    )
    if type(result) is not int or result < 0:
        raise RedisOperationError("Unable to confirm Free quota")
    return result
