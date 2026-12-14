"""Redis lease для (flow_id, node_id)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

from core.clients.redis_client import RedisClient
from core.config.models import SandboxGuestConfig
from core.sandbox.guest.models import (
    GuestLease,
    GuestLeaseCapError,
    GuestLeaseConflictError,
    GuestLogLine,
)
from core.types import JsonValue

_LEASE_PREFIX = "guest:lease:"
_COMPANY_COUNT_PREFIX = "guest:lease_count:company:"
_CLUSTER_COUNT_KEY = "guest:lease_count:cluster"
_COUNT_LOCK_KEY = "guest:lease_count:lock"
_TASK_PREFIX = "guest:task:"
_BUILD_LOCK_KEY = "guest:build_lock"
_LOG_PREFIX = "guest:logs:"

_ACQUIRE_LUA = """
local lease_key = KEYS[1]
local company_key = KEYS[2]
local cluster_key = KEYS[3]
local lease_json = ARGV[1]
local ttl = tonumber(ARGV[2])
local max_company = tonumber(ARGV[3])
local max_cluster = tonumber(ARGV[4])
local function expire_at_least(key, wanted)
  local current = redis.call('TTL', key)
  if current < 0 or wanted > current then
    redis.call('EXPIRE', key, wanted)
  end
end
if redis.call('EXISTS', lease_key) == 1 then
  return {-1, 0, 0}
end
local company = tonumber(redis.call('GET', company_key) or '0')
local cluster = tonumber(redis.call('GET', cluster_key) or '0')
if company >= max_company then
  return {0, company, cluster}
end
if cluster >= max_cluster then
  return {0, company, cluster}
end
redis.call('INCR', company_key)
expire_at_least(company_key, ttl)
redis.call('INCR', cluster_key)
expire_at_least(cluster_key, ttl)
redis.call('SET', lease_key, lease_json, 'EX', ttl)
return {1, company + 1, cluster + 1}
"""

_REPLACE_LUA = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then
  return 0
end
redis.call('SET', KEYS[1], ARGV[2], 'KEEPTTL')
return 1
"""

_UNLOCK_LUA = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then
  return 0
end
return redis.call('DEL', KEYS[1])
"""

_RELEASE_LUA = """
local lease_key = KEYS[1]
local company_key = KEYS[2]
local cluster_key = KEYS[3]
if redis.call('GET', lease_key) ~= ARGV[1] then
  return 0
end
redis.call('DEL', lease_key)
local company = tonumber(redis.call('GET', company_key) or '0')
if company > 0 then
  redis.call('DECR', company_key)
end
local cluster = tonumber(redis.call('GET', cluster_key) or '0')
if cluster > 0 then
  redis.call('DECR', cluster_key)
end
return 1
"""

_IMAGE_REF_INCR = """
local key = KEYS[1]
local ttl = tonumber(ARGV[1])
local n = redis.call('INCR', key)
local current = redis.call('TTL', key)
if current < 0 or ttl > current then
  redis.call('EXPIRE', key, ttl)
end
return n
"""

_IMAGE_REF_DECR = """
local key = KEYS[1]
local n = tonumber(redis.call('GET', key) or '0')
if n <= 1 then
  redis.call('DEL', key)
  return 0
end
return redis.call('DECR', key)
"""

_LOG_APPEND_LUA = """
local key = KEYS[1]
local payload = ARGV[1]
local max_lines = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
redis.call('LPUSH', key, payload)
redis.call('LTRIM', key, 0, max_lines - 1)
redis.call('EXPIRE', key, ttl)
return redis.call('LLEN', key)
"""

_LOG_LIST_LUA = """
return redis.call('LRANGE', KEYS[1], 0, -1)
"""


def lease_key(flow_id: str, node_id: str) -> str:
    return f"{_LEASE_PREFIX}{flow_id}:{node_id}"


def logs_key(flow_id: str, node_id: str) -> str:
    return f"{_LOG_PREFIX}{flow_id}:{node_id}"


def _lua_int(result: JsonValue, *, label: str) -> int:
    if isinstance(result, bool):
        raise RuntimeError(f"{label} returned bool")
    if isinstance(result, int):
        return result
    if isinstance(result, str) and result.lstrip("-").isdigit():
        return int(result)
    raise RuntimeError(f"{label} returned {type(result).__name__}")


class GuestLeaseStore:
    def __init__(self, redis: RedisClient, farm: SandboxGuestConfig) -> None:
        self._redis: RedisClient = redis
        self._farm: SandboxGuestConfig = farm

    async def get(self, flow_id: str, node_id: str) -> GuestLease | None:
        raw = await self._redis.get(lease_key(flow_id, node_id))
        if raw is None:
            return None
        return GuestLease.model_validate_json(raw)

    async def replace(self, previous: GuestLease, current: GuestLease) -> None:
        """Обновляет только прочитанную версию аренды, сохраняя абсолютный срок."""
        if (
            previous.guest_lease_id != current.guest_lease_id
            or previous.flow_id != current.flow_id
            or previous.node_id != current.node_id
            or previous.company_id != current.company_id
            or previous.user_id != current.user_id
            or previous.image_digest != current.image_digest
            or previous.started_at != current.started_at
        ):
            raise ValueError("guest lease identity is immutable")
        result = await self._redis.eval(
            _REPLACE_LUA,
            1,
            lease_key(previous.flow_id, previous.node_id),
            previous.model_dump_json(),
            current.model_dump_json(),
        )
        if _lua_int(result, label="lease replace") != 1:
            raise GuestLeaseConflictError("guest lease changed or expired")

    async def acquire_new(self, lease: GuestLease, *, ttl_seconds: int) -> None:
        owner = await self._acquire_count_lock()
        try:
            if await self._try_acquire(lease, ttl_seconds=ttl_seconds):
                return
            await self._rebuild_counts()
            if await self._try_acquire(lease, ttl_seconds=ttl_seconds):
                return
            raise GuestLeaseCapError("guest lease cap exceeded")
        finally:
            await self._unlock(_COUNT_LOCK_KEY, owner)

    async def _try_acquire(self, lease: GuestLease, *, ttl_seconds: int) -> bool:
        result = await self._redis.eval(
            _ACQUIRE_LUA,
            3,
            lease_key(lease.flow_id, lease.node_id),
            f"{_COMPANY_COUNT_PREFIX}{lease.company_id}",
            _CLUSTER_COUNT_KEY,
            lease.model_dump_json(),
            ttl_seconds,
            self._farm.max_leases_per_company,
            self._farm.max_leases_cluster,
        )
        if not isinstance(result, list) or len(result) != 3:
            raise RuntimeError(f"guest lease acquire lua returned {type(result).__name__}")
        flag = result[0]
        if flag in {-1, "-1"}:
            raise GuestLeaseConflictError("guest lease already exists")
        if flag == 0 or flag == "0":
            return False
        if flag not in {1, "1"}:
            raise RuntimeError(f"guest lease acquire unexpected flag: {flag!r}")
        return True

    async def rebuild_counts(self) -> None:
        owner = await self._acquire_count_lock()
        try:
            await self._rebuild_counts()
        finally:
            await self._unlock(_COUNT_LOCK_KEY, owner)

    async def _rebuild_counts(self) -> None:
        leases = await self.list_all()
        by_company: dict[str, int] = {}
        for lease in leases:
            company_id = lease.company_id
            if company_id not in by_company:
                by_company[company_id] = 0
            by_company[company_id] += 1
        ttl = self._farm.max_lifetime_seconds
        count_keys = await self._redis.scan_keys(f"{_COMPANY_COUNT_PREFIX}*")
        live_company_keys = {
            f"{_COMPANY_COUNT_PREFIX}{company_id}" for company_id in by_company
        }
        stale = [key for key in count_keys if key not in live_company_keys]
        if stale:
            deleted = await self._redis.delete(*stale)
            _ = deleted
        if not leases:
            deleted_cluster = await self._redis.delete(_CLUSTER_COUNT_KEY)
            _ = deleted_cluster
            return
        cluster_ok = await self._redis.set(_CLUSTER_COUNT_KEY, str(len(leases)), ttl=ttl)
        if not cluster_ok:
            raise RuntimeError("Redis set failed for guest cluster lease count")
        for company_id, n in by_company.items():
            company_ok = await self._redis.set(
                f"{_COMPANY_COUNT_PREFIX}{company_id}",
                str(n),
                ttl=ttl,
            )
            if not company_ok:
                raise RuntimeError(f"Redis set failed for guest company lease count {company_id}")

    async def release(self, lease: GuestLease) -> bool:
        owner = await self._acquire_count_lock()
        try:
            result = await self._redis.eval(
                _RELEASE_LUA,
                3,
                lease_key(lease.flow_id, lease.node_id),
                f"{_COMPANY_COUNT_PREFIX}{lease.company_id}",
                _CLUSTER_COUNT_KEY,
                lease.model_dump_json(),
            )
            return _lua_int(result, label="lease release") == 1
        finally:
            await self._unlock(_COUNT_LOCK_KEY, owner)

    async def _acquire_count_lock(self) -> str:
        # SET счётчика в rebuild_counts затирает параллельный INCR другой компании.
        owner = uuid.uuid4().hex
        deadline = asyncio.get_running_loop().time() + 30
        while True:
            if await self._redis.set_nx(_COUNT_LOCK_KEY, owner, 30):
                return owner
            if asyncio.get_running_loop().time() >= deadline:
                raise RuntimeError("guest lease count lock was not released")
            await asyncio.sleep(0.05)

    async def _unlock(self, key: str, owner: str) -> None:
        _ = await self._redis.eval(_UNLOCK_LUA, 1, key, owner)

    async def list_all(self) -> list[GuestLease]:
        keys = await self._redis.scan_keys(f"{_LEASE_PREFIX}*")
        leases: list[GuestLease] = []
        for key in keys:
            raw = await self._redis.get(key)
            if raw is None:
                continue
            leases.append(GuestLease.model_validate_json(raw))
        return leases

    async def store_task(self, generation: str, task_id: str, payload: str, *, ttl_seconds: int) -> None:
        ok = await self._redis.set(f"{_TASK_PREFIX}{generation}:{task_id}", payload, ttl=ttl_seconds)
        if not ok:
            raise RuntimeError("Redis set failed for guest A2A task")

    async def get_task(self, generation: str, task_id: str) -> str | None:
        return await self._redis.get(f"{_TASK_PREFIX}{generation}:{task_id}")

    async def incr_image_ref(self, digest: str, *, ttl_seconds: int) -> int:
        result: JsonValue = await self._redis.eval(
            _IMAGE_REF_INCR,
            1,
            f"guest:image_ref:{digest}",
            ttl_seconds,
        )
        return _lua_int(result, label="image ref incr")

    async def decr_image_ref(self, digest: str) -> int:
        result: JsonValue = await self._redis.eval(
            _IMAGE_REF_DECR,
            1,
            f"guest:image_ref:{digest}",
        )
        return _lua_int(result, label="image ref decr")

    async def acquire_build_lock(self, digest: str, *, ttl_seconds: int) -> str | None:
        owner = f"{digest}:{uuid.uuid4().hex}"
        acquired = await self._redis.set_nx(_BUILD_LOCK_KEY, owner, ttl_seconds)
        return owner if acquired else None

    async def read_build_lock(self) -> str | None:
        return await self._redis.get(_BUILD_LOCK_KEY)

    async def release_build_lock(self, owner: str) -> None:
        await self._unlock(_BUILD_LOCK_KEY, owner)

    async def acquire_slot_lock(self, flow_id: str, node_id: str, *, ttl_seconds: int) -> str | None:
        owner = uuid.uuid4().hex
        acquired = await self._redis.set_nx(
            f"guest:slot_lock:{flow_id}:{node_id}", owner, ttl_seconds
        )
        return owner if acquired else None

    async def release_slot_lock(self, flow_id: str, node_id: str, owner: str) -> None:
        await self._unlock(f"guest:slot_lock:{flow_id}:{node_id}", owner)

    async def append_log(
        self,
        flow_id: str,
        node_id: str,
        line: GuestLogLine,
    ) -> None:
        ttl = self._farm.max_lifetime_seconds * 24
        result = await self._redis.eval(
            _LOG_APPEND_LUA,
            1,
            logs_key(flow_id, node_id),
            line.model_dump_json(),
            self._farm.log_lines_max,
            ttl,
        )
        _ = _lua_int(result, label="guest log append")

    async def list_logs(self, flow_id: str, node_id: str) -> list[GuestLogLine]:
        raw = await self._redis.eval(_LOG_LIST_LUA, 1, logs_key(flow_id, node_id))
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise RuntimeError(f"guest logs LRANGE returned {type(raw).__name__}")
        items: list[GuestLogLine] = []
        for entry in reversed(raw):
            if not isinstance(entry, str) or entry.strip() == "":
                raise RuntimeError("guest log line must be a JSON string")
            items.append(GuestLogLine.model_validate_json(entry))
        return items

    def remaining_ttl(self, lease: GuestLease) -> int:
        now = datetime.now(timezone.utc)
        lifetime_left = self._farm.max_lifetime_seconds - int(
            (now - lease.started_at).total_seconds()
        )
        if lifetime_left < 1:
            if lease.in_flight > 0:
                raise RuntimeError("guest lease lifetime expired while in-flight")
            raise RuntimeError("guest lease TTL already expired")
        return lifetime_left
