"""Управление одной остановкой SDK. Канал ограничен компанией, пользователем и запуском."""

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from core.clients.redis_client import RedisClient
from core.models.base import StrictBaseModel
from core.types import JsonObject

type DebugAction = Literal["into", "over", "out", "continue", "stop"]
type Line = Annotated[int, Field(strict=True, gt=0, le=1_000_000)]
_TTL = 600
_CAS = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
return 1
"""



class DebugSession(StrictBaseModel):
    session_id: UUID
    breakpoints: list[Line] = Field(default_factory=list, max_length=128)


class DebugCommand(StrictBaseModel):
    session_id: UUID
    pause_id: UUID | None = None
    action: DebugAction | None = None


class DebugPause(StrictBaseModel):
    line: Line
    stack: list[str] = Field(min_length=1, max_length=64)
    variables: JsonObject
    pause_id: UUID


class DebugStatus(StrictBaseModel):
    pause: DebugPause | None = None


class DebugChannel:
    def __init__(self, redis: RedisClient, company: str, user: str, session_id: UUID) -> None:
        scope = json.dumps([company, user, str(session_id)]).encode()
        self.key: str = "sandbox:debug:" + hashlib.sha256(scope).hexdigest()
        self.redis: RedisClient = redis

    async def start(self) -> None:
        if not await self.redis.set_nx(self.key, "run", _TTL):
            raise ValueError("Debug session already active")

    async def close(self) -> None:
        _ = await self.redis.delete(self.key)

    async def _replace(self, current: str, next_value: str) -> None:
        if await self.redis.eval(_CAS, 1, self.key, current, next_value, _TTL) != 1:
            raise ValueError("Debug session changed")

    async def control(self, command: DebugCommand) -> DebugStatus:
        value = await self.redis.get(self.key)
        if command.action == "stop":
            if value:
                await self._replace(value, "stop")
            return DebugStatus()
        if command.action:
            if not value or not value.startswith("{") or DebugPause.model_validate_json(value).pause_id != command.pause_id:
                raise ValueError("Stale debug command")
            await self._replace(value, command.action)
            return DebugStatus()
        if value and value.startswith("{"):
            return DebugStatus(pause=DebugPause.model_validate_json(value))
        return DebugStatus()
