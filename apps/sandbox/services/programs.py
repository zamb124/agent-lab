"""Запуск опубликованной программы в пространстве активной компании."""

from __future__ import annotations

from apps.sandbox.capability.services.registry import CapabilityRegistry
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    verify_execution_context,
)
from core.capabilities.models import CapabilityInvocation
from core.context.context import require_active_company
from core.models.base import StrictBaseModel
from core.sandbox.build import ProgramWorker
from core.sandbox.program import program_scope
from core.sandbox.registry import SandboxProgram
from core.types import JsonObject, parse_json_object


class ProgramInput(StrictBaseModel):
    args: JsonObject
    state: JsonObject
    metadata: JsonObject


class ProgramService:
    def __init__(self, worker: ProgramWorker, registry: CapabilityRegistry) -> None:
        self._worker: ProgramWorker = worker
        self._registry: CapabilityRegistry = registry

    async def execute(
        self, program_id: str, data: ProgramInput, *, timeout: int, context: CapabilityExecutionContext | None = None
    ) -> JsonObject:
        company_id = require_active_company().company_id
        if self._worker.scope != program_scope(company_id):
            raise ValueError("worker belongs to another company")
        if context is not None:
            verify_execution_context(context)
            if context.company_id != company_id:
                raise ValueError("invocation belongs to another company")
        program = await SandboxProgram.require_published(program_id)

        async def call(body: bytes) -> bytes:
            if context is None:
                raise PermissionError("capabilities require a signed invocation")
            invocation = CapabilityInvocation.model_validate_json(body)
            response = await self._registry.call(CapabilityCallRequest(
                context=context, name=invocation.name, args=invocation.args,
                kwargs=invocation.kwargs, state=invocation.state,
            ))
            return response.model_dump_json().encode()

        raw = await self._worker.invoke(
            program.manifest_digest, build=False, payload=data.model_dump_json().encode(), timeout=timeout, call=call
        )
        return parse_json_object(raw, "program result")
