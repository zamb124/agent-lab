"""Run the public SDK inside a single-use Kata guest with one signed grant."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal
from uuid import uuid4

from core.capabilities import (
    CapabilityLanguage,
    CodeExecutionResponse,
    CodeValidationRequest,
    CodeValidationResponse,
)
from core.capabilities.models import function_sandbox_policy
from core.clients.sandbox_client import SandboxClient
from core.tracing.models import Span
from core.types import JsonObject
from tests.sandbox.publication import signed_invocation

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


class ToolVm:
    """Share immutable program IDs within a suite. No actor, grant, or state is cached."""

    def __init__(self) -> None:
        self._programs: dict[tuple[str, CapabilityLanguage, str], CodeValidationResponse] = {}
        self.observed: set[tuple[str, str, str]] = set()

    def confirm_rejection(
        self, language: CapabilityLanguage, tool: str,
        reason: Literal["boundary", "missing_binding", "missing_connection", "missing_credentials"],
    ) -> None:
        self.observed.remove((language, tool, "failed"))
        self.observed.add((language, tool, reason))

    async def invoke(
        self,
        client: SandboxClient,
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
            client,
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
        client: SandboxClient,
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
        grant = [f"tools.{tool}"]
        _, context = signed_invocation(
            user, key, grant, tool_call_id=key, session_key=session_key, namespace=namespace,
        )
        identity = (context.company_id, language, source)
        if identity not in self._programs:
            request = CodeValidationRequest(
                kind="node",
                language=language,
                code=source,
                context=context,
                capability_manifest=await client.manifest(),
                wall_time_limit_seconds=120,
                sandbox=function_sandbox_policy(120),
            )
            publication = await client.validate(request, timeout=260)
            assert publication.valid and publication.program_id, publication.error
            self._programs[identity] = publication
            _, context = signed_invocation(
                user, key, grant, tool_call_id=key, session_key=session_key, namespace=namespace,
            )
        trace_id = uuid4().hex
        context.trace_id = trace_id
        invocation = self._programs[identity].invocation(
            context=context,
            args=arguments,
            timeout_seconds=120,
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
        reply = await client.execute(invocation, timeout=130)
        await assert_vm_execution(trace_id, context.flow_id, key, reply)
        outcome = reply.interrupt.kind if reply.interrupt else reply.status
        self.observed.add((language, tool, outcome))
        return reply
