"""Run the public SDK inside a single-use Kata guest with one signed grant."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Literal, NamedTuple, final
from uuid import uuid4

from core.capabilities import (
    CapabilityLanguage,
    CodeExecutionResponse,
    CodeValidationResponse,
)
from core.capabilities.models import function_sandbox_policy
from core.context.context import require_active_company
from core.tracing.models import Span
from core.types import JsonObject
from tests.fixtures.shared_setup import SharedSetup
from tests.sandbox.evidence import FunctionRequest, guest_phase
from tests.sandbox.publication import SandboxActor, SandboxSdk

_NODE = """async function run(args, state) {
  return await tools.call(args.tool, args.input);
}
"""

PROGRAMS: dict[CapabilityLanguage, str] = {
    "python": """async def run(args, state):
    return await tools.call(args["tool"], **args["input"])
""",
    "javascript": _NODE,
    "typescript": _NODE,
    "go": """package main

func run(args map[string]any, state map[string]any) (any, error) {
    return tools.Call(args["tool"].(string), args["input"].(map[string]any))
}
""",
    "csharp": """using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    return await tools.Call((string)args["tool"]!, (Dictionary<string, object?>)args["input"]!);
}
""",
}


async def assert_vm_execution(
    trace_id: str, flow_id: str, node_id: str, reply: CodeExecutionResponse,
) -> None:
    spans = await Span.list_for_trace_by_start_time_asc(trace_id)
    runs = [
        s
        for s in spans
        if s.operation_name == "sandbox.compute"
        and s.attributes["sandbox.activity"] == "run"
        and s.attributes["sandbox.node_id"] == node_id
    ]
    assert len(runs) == 1, (
        trace_id, node_id, len(runs), reply.status,
        (reply.error.stage, reply.error.message) if reply.error else None,
    )
    run = runs[0]
    assert run.attributes["platform.flow_id"] == flow_id
    duration = run.attributes["sandbox.elapsed_us"]
    assert isinstance(duration, int) and duration > 0
    assert run.end_time is not None and run.end_time - run.start_time == timedelta(microseconds=duration)


class ProgramKey(NamedTuple):
    company_id: str
    language: CapabilityLanguage
    source: str


@final
class Publications:
    """Share compiled program IDs across all workers and controllers of one run."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._programs: dict[ProgramKey, str] = {}

    async def resolve(
        self, key: ProgramKey, publish: Callable[[], Awaitable[CodeValidationResponse]],
    ) -> CodeValidationResponse:
        async def validate() -> str:
            response = await publish()
            assert response.valid and response.program_id, response.error
            return response.program_id

        if key not in self._programs:
            directory = self.directory / hashlib.sha256(json.dumps(key).encode()).hexdigest()
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._programs[key] = await SharedSetup(directory).program_id("sandbox-program", validate)
        return CodeValidationResponse(valid=True, program_id=self._programs[key])


@final
class ToolVm:
    """Share immutable program IDs within a suite. No actor, grant, or state is cached."""

    def __init__(self, publications: Publications, request: FunctionRequest, sdk: SandboxSdk) -> None:
        self._publications = publications
        self._request = request
        self.sdk = sdk
        self.observed: set[tuple[str, str, str]] = set()

    def confirm_rejection(
        self, language: CapabilityLanguage, tool: str,
        reason: Literal["boundary", "missing_binding", "missing_connection", "missing_credentials"],
    ) -> None:
        self.observed.remove((language, tool, "failed"))
        self.observed.add((language, tool, reason))

    async def invoke(
        self,
        language: CapabilityLanguage,
        user: str,
        tool: str,
        arguments: JsonObject,
        *,
        state: JsonObject | None = None,
        execution_id: str | None = None,
        session_key: str | None = None,
        namespace: str | None = None,
    ) -> CodeExecutionResponse:
        return await self.run(
            language,
            user,
            tool,
            PROGRAMS[language],
            {"tool": tool, "input": arguments},
            state=state,
            execution_id=execution_id,
            session_key=session_key,
            namespace=namespace,
        )

    async def run(
        self,
        language: CapabilityLanguage,
        user: str,
        tool: str,
        source: str,
        arguments: JsonObject,
        *,
        state: JsonObject | None = None,
        execution_id: str | None = None,
        session_key: str | None = None,
        namespace: str | None = None,
    ) -> CodeExecutionResponse:
        key = execution_id or uuid4().hex
        actor = SandboxActor(
            user, key, (f"tools.{tool}",), tool_call_id=key, session_key=session_key, namespace=namespace,
        )

        policy = function_sandbox_policy(120)

        async def publish() -> CodeValidationResponse:
            with guest_phase(self._request, "validate"):
                return await self.sdk.publish(language, source, actor, policy=policy, timeout=260)

        identity = ProgramKey(require_active_company().company_id, language, source)
        with guest_phase(self._request, "resolve"):
            program = await self._publications.resolve(identity, publish)
        context = actor.context()
        trace_id = uuid4().hex
        context.trace_id = trace_id
        invocation = program.invocation(
            context=context,
            args=arguments,
            timeout_seconds=policy.limits.wall_time_limit_seconds,
            state={
                **(state or {}),
                "user_id": user,
                "task_id": key,
                "context_id": context.context_id,
                "session_id": context.session_id,
                "flow_id": context.flow_id,
                "branch_id": context.branch_id,
            },
        )
        with guest_phase(self._request, f"execute.{tool}"):
            reply = await self.sdk.client.execute(invocation, timeout=130)
        with guest_phase(self._request, "trace"):
            await assert_vm_execution(trace_id, context.flow_id, key, reply)
        outcome = reply.interrupt.kind if reply.interrupt else reply.status
        self.observed.add((language, tool, outcome))
        return reply
