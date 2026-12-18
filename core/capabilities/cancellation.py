"""One cancellation marker for a company task, shared by Flows and Sandbox."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from core.capabilities.models import (
    CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS,
    FLOW_EXECUTION_MAX_SECONDS,
)
from core.clients.redis_client import RedisClient, RedisOperationError
from core.context.capability import check_membership_revocation

EXECUTION_RETENTION_SECONDS = FLOW_EXECUTION_MAX_SECONDS + int(CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS)
CANCELLATION_POLL_SECONDS = 0.5


class ExecutionCancelled(PermissionError):
    """Execution was revoked by the task owner."""


@dataclass(frozen=True, slots=True)
class TaskCancellation:
    company_id: str
    task_id: str
    redis: RedisClient

    @property
    def scope(self) -> str:
        # Untrusted identifiers must never select a Redis hash slot or collide at a delimiter.
        identity = json.dumps([self.company_id, self.task_id], separators=(",", ":"))
        digest = hashlib.sha256(identity.encode()).hexdigest()
        return f"execution:{{{digest}}}"

    @property
    def key(self) -> str:
        return f"{self.scope}:cancelled"

    async def cancel(self) -> None:
        if not await self.redis.set(self.key, "1", ttl=EXECUTION_RETENTION_SECONDS):
            raise RedisOperationError("Could not persist task cancellation")

    async def is_cancelled(self) -> bool:
        return await self.redis.get(self.key) is not None

    async def check(self, *, user_id: str | None = None) -> None:
        if await self.is_cancelled():
            raise ExecutionCancelled("Task cancelled")
        if user_id is not None:
            await check_membership_revocation(user_id, self.company_id)
