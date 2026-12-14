"""Ограниченный журнал публикации и запуска проектов."""
from core.clients.redis_client import RedisClient
from core.config.models import SandboxGuestConfig
from core.sandbox.guest.models import GuestLogLine
from core.types import JsonValue

_LOG_PREFIX = "guest:logs:"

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


class ProjectLogs:
    def __init__(self, redis: RedisClient, config: SandboxGuestConfig) -> None:
        self._redis: RedisClient = redis
        self._config: SandboxGuestConfig = config

    async def append_log(
        self,
        flow_id: str,
        node_id: str,
        line: GuestLogLine,
    ) -> None:
        ttl = self._config.log_retention_seconds
        result = await self._redis.eval(
            _LOG_APPEND_LUA,
            1,
            logs_key(flow_id, node_id),
            line.model_dump_json(),
            self._config.log_lines_max,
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
