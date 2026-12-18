"""Запуск опубликованной программы в пространстве активной компании."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from pydantic import Field

from apps.sandbox.services.pool import ProgramPool
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityCallResponse,
    CapabilityExecutionContext,
    verify_execution_context,
)
from core.capabilities.debug import Debugger
from core.capabilities.models import CapabilityInvocation
from core.config.models import DatabaseConfig
from core.context.scope import require_active_company_id
from core.db.advisory_lock import session_advisory_lock
from core.models.base import StrictBaseModel
from core.sandbox.build import ProgramAttempt, ProgramBuild, ProgramWorker
from core.sandbox.program import ProgramStore, program_scope
from core.sandbox.registry import SandboxProgram
from core.types import JsonObject, JsonValue, parse_json_object

type Gateway = Callable[[CapabilityCallRequest], Awaitable[CapabilityCallResponse]]


class ProgramInput(StrictBaseModel):
    args: JsonObject
    state: JsonObject
    metadata: JsonObject
    env: dict[str, str] = Field(default_factory=dict)


@dataclass(slots=True)
class ReadyProgram:
    """До назначения у VM нет входных данных и полномочий вызова."""

    _company_id: str
    _attempt: ProgramAttempt
    _gateway: Gateway | None
    is_function: bool
    hot: bool
    completed: bool = field(init=False, default=False)

    async def execute(
        self, data: ProgramInput, *, context: CapabilityExecutionContext | None = None,
        debugger: Debugger | None = None,
    ) -> JsonObject:
        if require_active_company_id() != self._company_id:
            raise ValueError("attempt belongs to another company")
        trusted = context.model_copy(deep=True) if context is not None else None
        if trusted is not None:
            _ = verify_execution_context(trusted)
            if trusted.company_id != self._company_id:
                raise ValueError("invocation belongs to another company")

        effects: list[JsonValue] = []

        async def call(body: bytes) -> bytes:
            if trusted is None or self._gateway is None:
                raise PermissionError("capabilities require a signed invocation")
            invocation = CapabilityInvocation.model_validate_json(body)
            if invocation.name == "debug.line":
                if debugger is None:
                    raise PermissionError("Debug session required")
                plan = await debugger.visit(invocation.kwargs)
                return CapabilityCallResponse(status="ok", result=plan).model_dump_json().encode()
            response = await self._gateway(CapabilityCallRequest(
                context=trusted, name=invocation.name, args=invocation.args,
                kwargs=invocation.kwargs, state=invocation.state,
            ))
            effects.extend(effect.model_dump(mode="json") for effect in response.platform_effects)
            return response.model_dump_json().encode()

        if self.is_function and data.env:
            raise ValueError("SDK functions do not accept environment overrides")
        assignment = self._attempt.assign(data.model_dump_json(exclude_defaults=True).encode(), call=call)
        raw = await debugger.run(assignment) if debugger else await assignment
        result = parse_json_object(raw, "program result")
        if "platform_effects" in result and result["platform_effects"] != effects:
            raise ValueError("program effects do not match the gateway invocation")
        if effects:
            result["platform_effects"] = effects
        self.completed = True
        return result


class ProgramService:
    def __init__(self, database: DatabaseConfig, pool: ProgramPool) -> None:
        self.pool: ProgramPool = pool
        self._database: DatabaseConfig = database

    @staticmethod
    def _owner(worker: ProgramWorker) -> str:
        company_id = require_active_company_id()
        if worker.scope != program_scope(company_id):
            raise ValueError("worker belongs to another company")
        return company_id

    async def publish(self, job: ProgramBuild, *, worker: ProgramWorker, timeout: int) -> SandboxProgram:
        """Один владелец сборки на полный ключ. Транзакция записи открывается только после установки."""
        _ = self._owner(worker)
        if job.scope != worker.scope:
            raise ValueError("program store belongs to another company")
        if not 1 <= timeout <= 600:
            raise ValueError("invalid publication timeout")
        program_id = SandboxProgram.identity(job.build_key)
        async with asyncio.timeout(timeout):
            previous = await SandboxProgram.get(program_id)
            if previous is None:
                async with session_advisory_lock(
                    self._database.shared_url, "sandbox.program", program_id, wait_timeout=timeout,
                ):
                    previous = await SandboxProgram.get(program_id)
                    if previous is None:
                        await self.pool.drain()
                        digest = await job.deploy(worker, timeout=timeout)
                        candidate = await asyncio.to_thread(job.publication, digest)
                        return await SandboxProgram.ensure_publication(candidate)
            await job.install(worker, previous.manifest_digest)
            return previous

    @asynccontextmanager
    async def reserve(
        self, program_id: str, *, store: ProgramStore, worker: ProgramWorker, timeout: int, gateway: Gateway | None = None,
    ) -> AsyncGenerator[ReadyProgram]:
        company_id = self._owner(worker)
        if store.scope != worker.scope:
            raise ValueError("program store belongs to another company")
        if not 1 <= timeout <= 600:
            raise ValueError("invalid reservation timeout")
        async with asyncio.timeout(timeout):
            program = await SandboxProgram.require_published(program_id)
            async with self.pool.reserve(program, store, worker) as (attempt, hot):
                ready = ReadyProgram(company_id, attempt, gateway, program.is_function, hot)
                yield ready
            if ready.completed:
                self.pool.replenish(program, store, worker, hot=ready.hot)
