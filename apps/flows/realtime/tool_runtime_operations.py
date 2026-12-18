"""Tool runtime для Sandbox: каждый platform tool как capability `tools.<tool_id>`.

Вызов исполняется в контексте подписанного `CapabilityExecutionContext`, а не сессии
вызывающего: контекст пользователя/компании поднимается из него, как в фоновой задаче.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from pydantic import Field, ValidationError

from apps.flows.di import Di
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.runners.capability_context import (
    check_execution_identity,
    inherit_execution_context,
)
from apps.flows.src.runners.tool_context_view import build_tool_context_view
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import active_tool_call_context
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.base import tool_sdk_method_name
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityCallResponse,
    CapabilityDefinition,
    CapabilityExecutionContext,
    CapabilityInterruptEnvelope,
    CapabilityManifest,
    verify_execution_context,
)
from core.capabilities.cancellation import ExecutionCancelled, TaskCancellation
from core.capabilities.tokens import assert_capability_allowed
from core.context import get_context
from core.context.capability import capability_context
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.types import JsonObject, require_json_object
from core.websocket import raise_conflict, raise_forbidden, raise_invalid

logger = get_logger(__name__)


class ToolRuntimeManifestPayload(StrictBaseModel):
    allowed_capabilities: list[str] | None = None


class ToolRuntimeCallPayload(StrictBaseModel):
    context: CapabilityExecutionContext
    tool_id: str = Field(min_length=1)
    arguments: JsonObject = Field(default_factory=dict)
    state: JsonObject = Field(default_factory=dict)


def _tool_capability_definition(
    *,
    tool_id: str,
    title: str | None,
    description: str | None,
    input_schema: JsonObject,
    tags: list[str],
) -> CapabilityDefinition:
    return CapabilityDefinition(
        name=f"tools.{tool_id}",
        title=title or tool_id,
        description=description or f"Platform tool {tool_id}",
        input_schema=input_schema,
        output_schema={"description": "JSON-результат platform tool; форма зависит от tool_id."},
        languages=list(CAPABILITY_LANGUAGES),
        tags=["tools", *tags],
        sdk_namespace="tools",
        sdk_method=tool_sdk_method_name(tool_id),
    )


async def collect_tool_runtime_capabilities(
    di: Di, *, allowed_capabilities: list[str] | None = None,
) -> dict[str, CapabilityDefinition]:
    """Builtin docs tools + tool_repository текущей компании, если context есть."""
    selected = None if allowed_capabilities is None else {
        name.removeprefix("tools.") for item in allowed_capabilities
        if (name := item.strip()).startswith("tools.") and name != "tools."
    }
    if selected is not None and not selected:
        return {}
    registry = di.tool_registry
    registry.register_builtin_tools()
    capabilities: dict[str, CapabilityDefinition] = {}
    for tool_id, tool in registry.list_all().items():
        if (selected is not None and tool_id not in selected) or not tool.listed_in_platform_tool_docs:
            continue
        capabilities[f"tools.{tool_id}"] = _tool_capability_definition(
            tool_id=tool_id,
            title=None,
            description=tool.description,
            input_schema=tool.parameters,
            tags=tool.get_tags(),
        )
    context = get_context()
    if context is not None and context.active_company is not None:
        # Calls by id resolve builtins first. A stored template must neither shadow
        # the running contract nor republish a builtin hidden from the SDK.
        builtin_ids = builtin_tool_ids()
        if selected is None:
            references = await ToolReference.list_by_tool_id_asc(limit=10000)
        else:
            references = list((await ToolReference.found_unique_by_tool_ids(sorted(selected - builtin_ids))).values())
        for tool in references:
            if tool.tool_id in builtin_ids or tool.parameters_schema is None:
                continue
            capabilities[f"tools.{tool.tool_id}"] = _tool_capability_definition(
                tool_id=tool.tool_id,
                title=tool.title or tool.name,
                description=tool.description,
                input_schema=tool.effective_parameters_schema(),
                tags=tool.tags or ["misc"],
            )
    return capabilities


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
    """Исполняет зарегистрированный platform tool по id под подписанным capability context."""
    _ = user
    claims = verify_execution_context(payload.context)
    try:
        assert_capability_allowed(claims, f"tools.{payload.tool_id}")
    except ValueError as exc:
        raise_forbidden(PermissionError(str(exc)))
    try:
        async with capability_context(payload.context):
            state = ExecutionState.model_validate({"branch_id": claims.branch_id, **payload.state})
            check_execution_identity(state, payload.context)
            _attach_durable_context(state, payload.context)
            tool = await di.tool_registry.materialize({"tool_id": payload.tool_id})
            await TaskCancellation(claims.company_id, claims.task_id, di.redis_client).check(user_id=claims.user_id)
            try:
                with inherit_execution_context(payload.context), _active_tool_runtime_context(payload, state):
                    result = await tool.run(payload.arguments, state)
            except FlowInterrupt as exc:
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
                raise_invalid(
                    ValueError(f"Tool {payload.tool_id} arguments failed validation: {exc.errors()}")
                )
            return CapabilityCallResponse(
                status="ok",
                result=result,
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
