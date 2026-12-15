"""Управление одной остановкой SDK. Канал ограничен компанией, пользователем и запуском."""

import asyncio
import hashlib
import json
import re
from collections.abc import Coroutine
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field

from core.clients.redis_client import RedisClient
from core.models.base import StrictBaseModel
from core.types import JsonObject, JsonValue
from core.utils.background import run_with_log_context

type DebugAction = Literal["into", "over", "out", "continue", "stop"]
type Line = Annotated[int, Field(strict=True, gt=0, le=1_000_000)]
_TTL = 600
_CAS = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
return 1
"""
_SECRET = re.compile("password|passwd|secret|token|authorization|api.?key|cookie|credential|private.?key", re.I)


class DebugSession(StrictBaseModel):
    session_id: UUID
    breakpoints: list[Line] = Field(default_factory=list, max_length=128)


class DebugCommand(StrictBaseModel):
    session_id: UUID
    pause_id: UUID | None = None
    action: DebugAction | None = None


class DebugFrame(StrictBaseModel):
    line: Line
    stack: list[str] = Field(min_length=1, max_length=64)
    variables: JsonObject


class DebugPause(DebugFrame):
    pause_id: UUID


class DebugStatus(StrictBaseModel):
    pause: DebugPause | None = None


def _preview(value: JsonValue, depth: int = 0) -> JsonValue:
    if isinstance(value, str):
        return value[:256]
    if isinstance(value, dict | list) and depth >= 3:
        return "…"
    if isinstance(value, dict):
        return {
            key[:100]: "•••" if _SECRET.search(key) else _preview(item, depth + 1)
            for key, item in list(value.items())[:12]
        }
    if isinstance(value, list):
        return [_preview(item, depth + 1) for item in value[:8]]
    return value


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

    async def pause(self, frame: DebugFrame) -> str:
        pause = DebugPause(line=frame.line, stack=frame.stack, variables=frame.variables, pause_id=uuid4())
        body = pause.model_dump_json()
        if len(body.encode()) > 65536:
            raise ValueError("Debug frame exceeds 64 KiB")
        await self._replace("run", body)
        while True:
            await asyncio.sleep(0.06)
            value = await self.redis.get(self.key)
            if not value or value == "stop":
                raise ValueError("Debug session stopped")
            if value != body:
                await self._replace(value, "run")
                return value


class Debugger:
    def __init__(self, channel: DebugChannel, session: DebugSession) -> None:
        self.channel: DebugChannel = channel
        self.breakpoints: set[int] = set(session.breakpoints)
        self.depth: int = 64

    async def run[T](self, assignment: Coroutine[object, object, T]) -> T:
        """Остановка действует и внутри цикла без точек останова."""
        task = run_with_log_context(assignment, name="sandbox-debug")
        try:
            while not task.done():
                done, _ = await asyncio.wait({task}, timeout=0.3)
                if not done and await self.channel.redis.get(self.channel.key) in (None, "stop"):
                    raise ValueError("Debug session stopped")
            return task.result()
        finally:
            if not task.done():
                _ = task.cancel()
                _ = await asyncio.gather(task, return_exceptions=True)

    async def visit(self, point: JsonObject) -> JsonObject:
        frame = DebugFrame.model_validate(point)
        depth = len(frame.stack)
        if depth > self.depth and frame.line not in self.breakpoints:
            raise ValueError("Unexpected debug pause")
        frame.stack = [name[:100] for name in frame.stack]
        variables = _preview(frame.variables)
        if isinstance(variables, dict):
            frame.variables = variables
        action = await self.channel.pause(frame)
        self.depth = {"continue": 0, "over": depth, "out": depth - 1, "into": 64}[action]
        return {"depth": self.depth, "breakpoints": sorted(self.breakpoints)}
