"""Генерация и исполнение кода через sandbox.codegen с применением эффектов и состояния Flows."""

from __future__ import annotations

import time
import uuid
from typing import Self

from pydantic import Field, model_validator

from apps.flows.src.durable_execution.models.contracts import build_projection_delta
from apps.flows.src.flow_ui.effects import apply_capability_platform_effects
from apps.flows.src.models.execution_limits import get_sandbox_wall_time_limit_seconds
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.runners.remote import (
    RemoteSandboxRunner,
    apply_runner_returned_state,
)
from apps.flows.src.runners.tool_context_view import build_tool_context_view
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.flow_interface_context import current_flow_interface
from apps.flows.src.runtime.tool_call_context import get_active_tool_call_context
from apps.flows.src.state import ExecutionState, parse_interrupt_body_from_external_dict
from apps.flows.src.state.cancellation import check_cancellation
from apps.flows.src.tools.authz_gate import check_tool_permission, permission_groups
from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.decorator import FunctionTool
from apps.flows.src.tools.sandbox_tool import SandboxTool
from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityLanguage,
    PlatformEffectEnvelope,
    verify_execution_context,
)
from core.capabilities.codegen import CodegenParameters
from core.capabilities.models import CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClientError
from core.types import JsonObject, require_json_object


class SandboxCodegenArgs(CodegenParameters):
    run_variables: JsonObject | None = Field(
        None,
        description="Variables merged into state.variables for task only. Send a JSON object string for arbitrary keys.",
    )

    @model_validator(mode="after")
    def pure_input(self) -> Self:
        if self.code is not None and self.run_variables is not None:
            raise ValueError("Ready code only accepts run_args, not run_variables")
        return self


async def _codegen_grants(state: ExecutionState) -> list[str]:
    """Resolve trusted methods from the current wave, never from model input or state."""
    active = get_active_tool_call_context()
    if (
        active is None or active.state is not state or active.tool_name != sandbox_codegen.name
        or not active.available_tools
    ):
        return []
    catalog = builtin_tools()
    permitted: dict[tuple[str, ...], bool] = {}
    methods: set[str] = set()
    for candidate in active.available_tools:
        if isinstance(candidate, CodeTool):
            if candidate.direct is None or candidate.has_bound_settings:
                continue
            if await check_tool_permission(candidate.permission, state.user_id, candidate.name):
                continue
            candidate = candidate.direct
        if not isinstance(candidate, FunctionTool) or not candidate.codegen_capability:
            continue
        owner = catalog.get(candidate.name)
        if (
            not isinstance(owner, FunctionTool)
            or not owner.same_declaration(candidate)
            or owner.codegen_capability != candidate.codegen_capability
            or owner.permission != candidate.permission
        ):
            continue
        groups = permission_groups(owner.permission)
        if groups not in permitted:
            permitted[groups] = await check_tool_permission(groups, state.user_id, owner.name) is None
        if permitted[groups]:
            methods.add(candidate.codegen_capability)
    return sorted(methods)


@SandboxTool.declare(
    name="sandbox_codegen",
    description=(
        "Supply task to generate a function using SDK capabilities, or code to run once on run_args without an LLM. Code has no SDK access unless uses selects permitted reads. "
        "Supports python, javascript, typescript, go and csharp. Only approved SDK methods attached to this node are available. Tasks cannot grant permissions or run local commands."
    ),
    effects=["code_execute"],
    listed_in_platform_tool_docs=False,
    tags=["misc"],
    parameters_model=SandboxCodegenArgs,
    confirmation_floor="approval",
)
async def sandbox_codegen(
    task: str | None = None,
    code: str | None = None,
    uses: list[str] | None = None,
    language: CapabilityLanguage = "python",
    entrypoint: str | None = None,
    run_args: JsonObject | None = None,
    run_variables: JsonObject | None = None,
    output_json_schema: str | None = None,
    max_iterations: int = 5,
    max_doc_chars: int = 120_000,
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
    sandbox_runner: RemoteSandboxRunner,
) -> JsonObject:
    await check_cancellation(state, refresh=True)
    state_view = build_tool_context_view(state) if task is not None else {}
    if run_variables:
        state_view["variables"] = {**state.variables, **run_variables}
    grants = ["sandbox.codegen"]
    if task is not None or uses:
        available = await _codegen_grants(state)
        if uses and not set(uses).issubset(available):
            raise PermissionError("Requested reads unavailable for this node")
        grants.extend(uses or available)
    wall_time = get_sandbox_wall_time_limit_seconds()
    execution_context = capability_execution_context(
        state, allowed_capabilities=grants,
        lifetime_seconds=wall_time * (2 if code is not None else max_iterations + 1),
    )
    signed = verify_execution_context(execution_context)
    if set(signed.allowed_capabilities) != set(grants):
        raise PermissionError("Use sandbox.codegen directly with an explicit SDK scope")
    if state.user_id != execution_context.user_id:
        raise PermissionError("Codegen actor differs from the signed execution context")
    request = CapabilityCallRequest(
        context=execution_context,
        name="sandbox.codegen",
        kwargs={
            "task": task,
            "code": code,
            "uses": uses,
            "language": language,
            "entrypoint": entrypoint,
            "run_args": run_args,
            "output_json_schema": output_json_schema,
            "max_iterations": max_iterations,
            "max_doc_chars": max_doc_chars,
            "state": state_view,
            "wall_time_limit_seconds": wall_time,
        },
    )
    try:
        response = await sandbox_client.call(
            request, timeout=max(0.0, signed.exp - time.time()) + CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS,
        )
    except ServiceClientError:
        await check_cancellation(state, refresh=True)
        raise
    await check_cancellation(state, refresh=True)
    result = require_json_object(response.result, "sandbox_codegen.result")
    if code is not None and (result.get("state") or result.get("platform_effects")):
        raise ValueError("Ready code cannot change platform state")
    exec_state = ExecutionState.model_validate(state_view) if task is not None else state
    final_state = result.get("state")
    if isinstance(final_state, dict) and final_state:
        apply_runner_returned_state(exec_state, final_state)
    effects_raw = result.get("platform_effects")
    if isinstance(effects_raw, list) and effects_raw:
        envelopes = [PlatformEffectEnvelope.model_validate(item) for item in effects_raw]
        apply_capability_platform_effects(
            exec_state,
            envelopes,
            context=execution_context,
            manifest=await sandbox_runner.manifest(
                allowed_capabilities=grants,
            ),
            interface=current_flow_interface(),
        )
    if result.get("interrupted"):
        interrupt = require_json_object(result.get("interrupt"), "sandbox_codegen.interrupt")
        correlation_id = interrupt.get("correlation_id")
        raise FlowInterrupt(
            body=parse_interrupt_body_from_external_dict(
                require_json_object(interrupt.get("body"), "sandbox_codegen.interrupt.body")
            ),
            correlation_id=uuid.UUID(correlation_id) if isinstance(correlation_id, str) else None,
        )
    after = build_tool_context_view(exec_state) if task is not None else {}
    delta = build_projection_delta(state_view, after)
    return {
        "success": True,
        "language": result["language"],
        "result": result.get("result"),
        "state_delta": delta.model_dump(mode="json", exclude_defaults=True),
        "final_code": result["final_code"],
        "attempts": result["attempts"],
        "trace": result["trace"],
    }
