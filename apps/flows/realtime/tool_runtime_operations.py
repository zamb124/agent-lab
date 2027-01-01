"""Tool runtime для Sandbox: каждый platform tool как capability `tools.<tool_id>`.

Вызов исполняется в контексте подписанного `CapabilityExecutionContext`, а не сессии
вызывающего: контекст пользователя/компании поднимается из него, как в фоновой задаче.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from pydantic import Field, ValidationError

from apps.flows.di import Di
from apps.flows.src.runners.capability_context import (
    check_execution_identity,
    inherit_execution_context,
)
from apps.flows.src.runners.tool_context_view import build_tool_context_view
from apps.flows.src.runners.tool_manifest import scoped_program
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import active_tool_call_context
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.authz_gate import check_tool_permission
from apps.flows.src.tools.sandbox_tool import SandboxTool
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityCallResponse,
    CapabilityDefinition,
    CapabilityExecutionContext,
    CapabilityInterruptEnvelope,
    CapabilityManifest,
    PlatformEffectEnvelope,
    verify_execution_context,
)
from core.capabilities.cancellation import ExecutionCancelled, TaskCancellation
from core.capabilities.operations import issue_platform_effect
from core.capabilities.tokens import assert_capability_allowed
from core.context.capability import capability_context
from core.files.file_ref import FileRef
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.types import JsonObject, require_json_object
from core.websocket import raise_conflict, raise_forbidden, raise_invalid, raise_not_found

logger = get_logger(__name__)


class ToolRuntimeManifestPayload(StrictBaseModel):
    allowed_capabilities: list[str] | None = None


class ToolRuntimeCallPayload(StrictBaseModel):
    context: CapabilityExecutionContext
    tool_id: str = Field(min_length=1)
    arguments: JsonObject = Field(default_factory=dict)
    state: JsonObject = Field(default_factory=dict)


async def collect_tool_runtime_capabilities(
    di: Di, *, allowed_capabilities: list[str] | None = None,
) -> dict[str, CapabilityDefinition]:
    if allowed_capabilities is not None:
        allowed_capabilities = [
            name.strip() for name in allowed_capabilities if name.strip().startswith("tools.")
        ]
        if not allowed_capabilities:
            return {}
    catalog = await di.sandbox_runner.manifest(allowed_capabilities=allowed_capabilities)
    return {op.name: op for op in catalog.capabilities if op.name.startswith("tools.")}


async def op_flows_tool_runtime_manifest(
    payload: ToolRuntimeManifestPayload,
    *,
    user: User,
    di: Di,
) -> CapabilityManifest:
    _ = user
    capabilities = await collect_tool_runtime_capabilities(di, allowed_capabilities=payload.allowed_capabilities)
    capability_list = [capabilities[name] for name in sorted(capabilities)]
    return CapabilityManifest(version="capabilities.v1", capabilities=capability_list)


async def op_flows_tool_runtime_call(
    payload: ToolRuntimeCallPayload,
    *,
    user: User,
    di: Di,
) -> CapabilityCallResponse:
    """Внешние вызовы проходят через общий контроль Sandbox."""
    if user.user_id != payload.context.user_id:
        raise_forbidden(PermissionError("Tool actor mismatch"))
    return await di.sandbox_client.invoke(
        CapabilityCallRequest(
            context=payload.context, name=f"tools.{payload.tool_id}",
            kwargs=payload.arguments, state=payload.state,
        ),
        timeout=120,
    )


class AuthorizedTool(StrictBaseModel):
    arguments: JsonObject


async def execute_graph_tool(
    request: CapabilityCallRequest, di: Di, *, apply: bool,
) -> CapabilityCallResponse | AuthorizedTool:
    """Выполнить действие графа по одноразовому допуску Sandbox."""
    payload = ToolRuntimeCallPayload(
        context=request.context, tool_id=request.name.removeprefix("tools."),
        arguments=request.kwargs, state=request.state,
    )
    claims = verify_execution_context(payload.context)
    try:
        assert_capability_allowed(claims, f"tools.{payload.tool_id}")
    except ValueError as exc:
        raise_forbidden(PermissionError(str(exc)))
    try:
        async with capability_context(payload.context):
            await TaskCancellation(claims.company_id, claims.task_id, di.redis_client).check(user_id=claims.user_id)
            try:
                if payload.tool_id in builtin_tool_ids():
                    tool = di.tool_registry.require_builtin(payload.tool_id)
                else:
                    stored = await scoped_program(
                        di.redis_client, claims.company_id, claims.tool_scope, payload.tool_id,
                    )
                    tool = await di.tool_registry.materialize(stored)
            except ValueError:
                raise_not_found(LookupError(f"Unknown tool {payload.tool_id!r}"))
            if payload.tool_id in builtin_tool_ids() and not tool.listed_in_platform_tool_docs:
                raise PermissionError("Tool is not published")
            effects: list[PlatformEffectEnvelope] = []
            state: ExecutionState | None = None
            try:
                if apply != (isinstance(tool, SandboxTool) and tool.has_flow_operation):
                    raise PermissionError("Unexpected Sandbox tool operation")
                if isinstance(tool, SandboxTool):
                    if claims.user_id is None:
                        raise PermissionError("Tool actor required")
                    reason = await check_tool_permission(tool.permission, claims.user_id, tool.name)
                    if reason:
                        raise PermissionError(reason)
                    if not apply:
                        arguments = tool.validated_arguments(payload.arguments)
                        if tool.bind_files is not None:
                            raw = payload.state.get("files", [])
                            if not isinstance(raw, list):
                                raise ValueError("Expected a list of file references")
                            arguments = tool.bind_arguments(arguments, [FileRef.model_validate(item) for item in raw])
                        return AuthorizedTool(arguments=arguments)
                state = ExecutionState.model_validate({"branch_id": claims.branch_id, **payload.state})
                check_execution_identity(state, payload.context)
                _attach_durable_context(state, payload.context)
                with inherit_execution_context(payload.context), _active_tool_runtime_context(payload, state):
                    if isinstance(tool, SandboxTool):
                        result = await tool.apply_operation(
                            tool.validated_arguments(payload.arguments), state,
                            lambda effect: effects.append(issue_platform_effect(request, effect)),
                        )
                    else:
                        result = await tool.run(payload.arguments, state)
            except FlowInterrupt as exc:
                if state is None:
                    raise
                body = require_json_object(exc.body.model_dump(mode="json"), "FlowInterrupt.body")
                raw_kind = body.get("kind")
                if not isinstance(raw_kind, str):
                    raise ValueError("FlowInterrupt.body.kind must be a string") from exc
                return CapabilityCallResponse(
                    status="interrupt",
                    state=build_tool_context_view(state),
                    interrupt=CapabilityInterruptEnvelope(
                        kind=raw_kind,
                        body=body,
                        correlation_id=str(exc.correlation_id) if exc.correlation_id is not None else None,
                    ),
                )
            except ValidationError as exc:
                logger.info(
                    "tool_runtime.arguments_invalid",
                    tool_id=payload.tool_id,
                    error_count=exc.error_count(),
                )
                issues = exc.errors(include_input=False, include_context=False, include_url=False)
                raise_invalid(ValueError(f"Tool {payload.tool_id} arguments failed validation: {issues}"))
            except ValueError as exc:
                raise_invalid(exc)
            return CapabilityCallResponse(
                status="ok",
                result=result,
                platform_effects=effects,
                state=build_tool_context_view(state),
            )
    except ExecutionCancelled as exc:
        raise_conflict(exc)
    except PermissionError as exc:
        raise_forbidden(exc)


def _attach_durable_context(
    state: ExecutionState,
    execution_context: CapabilityExecutionContext,
) -> None:
    state.attach_durable_node_context(
        execution_branch_id=execution_context.durable_execution_branch_id,
        node_schedule_sequence=execution_context.durable_node_schedule_sequence,
        superstep_sequence=execution_context.durable_superstep_sequence,
    )


@contextmanager
def _active_tool_runtime_context(
    payload: ToolRuntimeCallPayload,
    state: ExecutionState,
) -> Generator[None, None, None]:
    source_node_id = payload.context.source_node_id
    source_tool_call_id = payload.context.source_tool_call_id
    if source_node_id is None and source_tool_call_id is None:
        yield
        return
    if source_node_id is None or source_tool_call_id is None:
        raise ValueError(
            "Capability tool runtime context requires both source_node_id and source_tool_call_id"
        )
    with active_tool_call_context(
        tool_name=payload.tool_id,
        tool_call_id=source_tool_call_id,
        node_id=source_node_id,
        state=state,
    ):
        yield
