"""Управление одной остановкой SDK. Канал ограничен компанией, пользователем и запуском."""

import hashlib
import json
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from core.capabilities.diagnostic import CodeExecutionErrorEnvelope
from core.clients.redis_client import RedisClient
from core.models.base import StrictBaseModel
from core.types import JsonObject, JsonValue

type DebugAction = Literal["into", "over", "out", "continue", "stop", "finish"]
type Line = Annotated[int, Field(strict=True, gt=0, le=1_000_000)]
_TTL = 600


class DebugSession(StrictBaseModel):
    session_id: UUID
    break_on_exception: bool = False
    breakpoints: list[Line] = Field(default_factory=list, max_length=128)


class DebugCommand(StrictBaseModel):
    session_id: UUID
    pause_id: UUID | None = None
    action: DebugAction | None = None
    cursor: UUID | None = None


class DebugValueInfo(StrictBaseModel):
    path: list[str | int] = Field(min_length=1, max_length=8)
    type_name: str
    status: Literal["value", "unassigned", "undefined", "masked", "partial", "unavailable", "numeric"]
    size: int | None = None
    cursor: UUID | None = None


class DebugPageEntry(DebugValueInfo):
    data: JsonValue


class DebugPage(StrictBaseModel):
    pause_id: UUID
    values: list[DebugPageEntry] = Field(min_length=1, max_length=64)
    next_cursor: UUID | None = None


class DebugPause(StrictBaseModel):
    line: Line
    stack: list[str] = Field(min_length=1, max_length=64)
    variables: JsonObject
    values: list[DebugValueInfo]
    truncated: bool
    call_id: UUID
    remaining_ms: int = Field(ge=0)
    pause_id: UUID


class DebugException(StrictBaseModel):
    error: CodeExecutionErrorEnvelope
    call_id: UUID
    remaining_ms: int = Field(ge=0)
    pause_id: UUID


class StaleDebugCommand(ValueError):
    """The pause has already been consumed or the invocation ended."""


class DebugStatus(StrictBaseModel):
    stale: bool = False
    pause: DebugPause | None = None
    exception: DebugException | None = None
    page: DebugPage | None = None

    @model_validator(mode="after")
    def check_payload(self) -> Self:
        if sum(value is not None for value in (self.pause, self.exception, self.page)) > 1:
            raise ValueError("Debug response must describe a single stop or page")
        return self


# A page and its remaining lifetime must come from the same paused invocation.
# Compare the one-use token before reading, even for retries of the same cursor.
_READ = """
local state = redis.call('GET', KEYS[1])
if not state then return nil end
local terminal = string.sub(state, 1, 10) == 'exception:'
if not terminal and string.sub(state, 1, 7) ~= 'paused:' then return nil end
if ARGV[1] ~= '' and state ~= ARGV[1] then return nil end
local data = redis.call('HGET', KEYS[2], ARGV[2])
local left = redis.call('PTTL', KEYS[2])
if not data or left <= 0 then return nil end
return {data, left, terminal and 1 or 0}
"""
_ADVANCE = """
local current = redis.call('GET', KEYS[1])
if not current then return 0 end
if ARGV[2] ~= 'stop' and (current ~= ARGV[1] or redis.call('EXISTS', KEYS[2]) == 0) then return 0 end
redis.call('DEL', KEYS[2])
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
return 1
"""


class DebugChannel:
    def __init__(self, redis: RedisClient, company: str, user: str, session_id: UUID) -> None:
        scope = json.dumps([company, user, str(session_id)]).encode()
        self.key: str = "sandbox:debug:" + hashlib.sha256(scope).hexdigest()
        self.redis: RedisClient = redis

    async def start(self) -> None:
        if not await self.redis.set_nx(self.key, "run", _TTL):
            raise ValueError("Debug session already active")

    @property
    def _pages(self) -> str:
        return self.key + ":pages"

    async def close(self) -> None:
        _ = await self.redis.eval("return redis.call('DEL', KEYS[1], KEYS[2])", 2, self.key, self._pages)

    async def control(self, command: DebugCommand) -> DebugStatus:
        kind = "exception" if command.action == "finish" else "paused"
        token = f"{kind}:{command.pause_id}" if command.pause_id else ""
        if command.cursor and (not token or command.action):
            raise StaleDebugCommand("Stale debug page")
        if command.action:
            changed = await self.redis.eval(_ADVANCE, 2, self.key, self._pages, token, command.action, _TTL)
            if not changed and command.action != "stop":
                raise StaleDebugCommand("Stale debug command")
            return DebugStatus()
        frame = await self.redis.eval(
            _READ, 2, self.key, self._pages, token, str(command.cursor) if command.cursor else "pause",
        )
        if frame is None:
            if command.cursor:
                raise StaleDebugCommand("Stale debug page")
            return DebugStatus()
        if not isinstance(frame, list) or not isinstance(frame[0], str) or not isinstance(frame[1], int):
            raise ValueError("Invalid debug response")
        if command.cursor:
            return DebugStatus(page=DebugPage.model_validate_json(frame[0]))
        if frame[2] == 1:
            exception = DebugException.model_validate_json(frame[0])
            exception.remaining_ms = frame[1]
            return DebugStatus(exception=exception)
        pause = DebugPause.model_validate_json(frame[0])
        pause.remaining_ms = frame[1]
        return DebugStatus(pause=pause)
