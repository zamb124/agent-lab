"""Atomic admission and lifetime of a signed Sandbox invocation."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from core.capabilities import CapabilityCallRequest, CapabilityExecutionTokenClaims
from core.capabilities.cancellation import (
    CANCELLATION_POLL_SECONDS,
    EXECUTION_RETENTION_SECONDS,
    ExecutionCancelled,
    TaskCancellation,
)
from core.capabilities.codegen import CODEGEN_MAX_GATEWAY_CALLS
from core.capabilities.tokens import execution_identity_digest
from core.clients.redis_client import RedisClient

# Both keys share the task's Redis hash tag. An allowed call is charged before
# dispatch, including calls whose response is later lost. Re-signing the same
# invocation may narrow the original ceiling and deadline, never extend them.
_ADMIT = """
if redis.call("EXISTS", KEYS[1]) == 1 then return -1 end
local deadline = tonumber(ARGV[1])
local ceiling = tonumber(ARGV[2])
local saved = redis.call("HMGET", KEYS[2], "deadline", "ceiling", "used")
if saved[1] then
    deadline = math.min(deadline, tonumber(saved[1]))
    if ceiling == 0 then ceiling = tonumber(saved[2]) end
    ceiling = math.min(ceiling, tonumber(saved[2]))
end
if deadline <= tonumber(redis.call("TIME")[1]) then return -2 end
if ceiling == 0 then return deadline end
local used = tonumber(saved[3]) or 0
if used >= ceiling then return -3 end
redis.call("HSET", KEYS[2], "deadline", deadline, "ceiling", ceiling, "used", used + 1)
if not saved[1] then redis.call("EXPIRE", KEYS[2], tonumber(ARGV[3])) end
return deadline
"""


class ExecutionDeadlineExceeded(TimeoutError):
    """The signed invocation has no execution time remaining."""


@dataclass(frozen=True, slots=True)
class ExecutionBudget:
    cancellation: TaskCancellation
    deadline: int
    user_id: str | None

    @classmethod
    async def admit(
        cls, redis: RedisClient, request: CapabilityCallRequest, claims: CapabilityExecutionTokenClaims,
    ) -> ExecutionBudget:
        marker = TaskCancellation(claims.company_id, claims.task_id, redis)
        ceiling = claims.max_calls
        if request.name == "sandbox.codegen" or "sandbox.codegen" in claims.allowed_capabilities:
            ceiling = min(ceiling or CODEGEN_MAX_GATEWAY_CALLS, CODEGEN_MAX_GATEWAY_CALLS)
        key = f"{marker.scope}:budget:{execution_identity_digest(request.context)}"
        deadline = await redis.eval(
            _ADMIT, 2, marker.key, key, str(claims.exp), str(ceiling), str(EXECUTION_RETENTION_SECONDS),
        )
        if type(deadline) is not int:
            raise RuntimeError("Invalid Sandbox admission response")
        if deadline == -1:
            raise ExecutionCancelled("Task cancelled")
        if deadline == -2:
            raise ExecutionDeadlineExceeded("Sandbox execution deadline exceeded")
        if deadline == -3:
            raise PermissionError("Sandbox execution max_calls exceeded")
        if deadline <= 0:
            raise RuntimeError("Unknown Sandbox admission response")
        return cls(marker, deadline, claims.user_id)

    async def run[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        """Cover generation, build, queue, guest and retries with one cancellable wait."""
        remaining = self.deadline - time.time()
        if remaining <= 0:
            raise ExecutionDeadlineExceeded("Sandbox execution deadline exceeded")
        timeout = asyncio.timeout(remaining)
        try:
            async with timeout:
                task = asyncio.ensure_future(operation())
                try:
                    while not task.done():
                        _ = await asyncio.wait({task}, timeout=CANCELLATION_POLL_SECONDS)
                        await self.cancellation.check(user_id=self.user_id)
                    return task.result()
                finally:
                    if not task.done():
                        _ = task.cancel()
                    _ = await asyncio.gather(task, return_exceptions=True)
        except TimeoutError as exc:
            if not timeout.expired():
                raise
            raise ExecutionDeadlineExceeded("Sandbox execution deadline exceeded") from exc
