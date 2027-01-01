"""Контекст выполнения кода и встроенных инструментов в Sandbox."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from apps.flows.config import get_settings as get_flows_settings
from apps.flows.src.runtime.tool_call_context import get_active_tool_call_context
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.flow_deadline import execution_expiry
from core.capabilities import CapabilityExecutionContext
from core.capabilities.codegen import CODEGEN_MAX_GATEWAY_CALLS
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    assert_capability_allowed,
    execution_token_exp,
    issue_execution_token,
    verify_execution_context,
)
from core.context import get_context
from core.logging import get_log_context
from core.models.flow_speech_settings import FlowSpeechSettings
from core.search.public import PUBLIC_SEARCH_SESSION_ISSUER
from core.utils.time import epoch_seconds

_PARENT_EXECUTION: ContextVar[CapabilityExecutionContext | None] = ContextVar(
    "flows_parent_execution", default=None,
)


def check_execution_identity(state: ExecutionState, execution: CapabilityExecutionContext) -> None:
    if (
        state.user_id != execution.user_id
        or state.task_id != execution.task_id
        or state.session_id != execution.session_id
        or state.context_id != execution.context_id
        or state.session_flow_id != execution.flow_id
        or state.branch_id != execution.branch_id
    ):
        raise PermissionError("Tool state does not match signed execution context")


@contextmanager
def inherit_execution_context(execution: CapabilityExecutionContext) -> Generator[None, None, None]:
    """Bind the verified parent even outside durable tool calls, without serializing it in state."""
    marker = _PARENT_EXECUTION.set(execution)
    try:
        yield
    finally:
        _PARENT_EXECUTION.reset(marker)


def capability_execution_context(
    state: ExecutionState,
    *,
    allowed_capabilities: list[str] | None = None,
    lifetime_seconds: int | None = None,
) -> CapabilityExecutionContext:
    """Контекст и signed execution_token для POST /capabilities/call.

    ``allowed_capabilities`` — grant списка capability; пустой/None — без ограничения
    (как у RemoteSandboxRunner для sandbox).
    """
    context = get_context()
    if context is None or context.active_company is None:
        raise ValueError("Capability call requires Context with active_company")
    company_id = context.active_company.company_id
    user_id = context.user.user_id
    parent = _PARENT_EXECUTION.get()
    if parent is not None:
        # Reissuing would reset the Redis call counter and extend the parent's lifetime.
        claims = verify_execution_context(parent)
        check_execution_identity(state, parent)
        if company_id != claims.company_id or user_id != claims.user_id:
            raise PermissionError("Nested capability actor differs from the signed execution context")
        for name in allowed_capabilities or ():
            assert_capability_allowed(claims, name)
        return parent
    settings = get_flows_settings()
    log_context = get_log_context()
    request_id = log_context.get("request_id")
    request_id_value = request_id if isinstance(request_id, str) and request_id.strip() else None
    tool_context = get_active_tool_call_context()
    source_node_id = tool_context.node_id if tool_context is not None else None
    source_tool_call_id = tool_context.tool_call_id if tool_context is not None else None
    namespace_raw = (context.active_namespace or "").strip()
    namespace = namespace_raw if namespace_raw and namespace_raw != "default" else None
    grant = list(allowed_capabilities) if allowed_capabilities is not None else []
    ttl = settings.capability_execution_token_ttl_seconds
    exp = execution_token_exp(ttl) if lifetime_seconds is None else execution_expiry(state, min(ttl, lifetime_seconds))
    scope = context.visitor_scope
    search_session = None
    if scope is not None and scope.issuer == PUBLIC_SEARCH_SESSION_ISSUER:
        if (scope.company_id != company_id or scope.flow_id != state.session_flow_id
                or scope.branch_id != state.branch_id):
            raise PermissionError("Search capability does not match the published conversation")
        search_session = scope.session_id
        exp = min(exp, epoch_seconds(scope.expires_at))
    speech = FlowSpeechSettings.from_metadata(context.metadata)
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id,
        user_id=user_id,
        public_embed_session_id=search_session,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
        session_id=state.session_id,
        task_id=state.task_id,
        context_id=state.context_id,
        channel=context.channel,
        request_id=request_id_value,
        durable_execution_branch_id=state.durable_execution_branch_id,
        durable_node_schedule_sequence=state.durable_node_schedule_sequence,
        durable_superstep_sequence=state.durable_superstep_sequence,
        source_node_id=source_node_id,
        source_tool_call_id=source_tool_call_id,
        namespace=namespace,
        speech=speech if speech.stt or speech.tts else None,
        allowed_capabilities=grant,
        max_calls=CODEGEN_MAX_GATEWAY_CALLS if "sandbox.codegen" in grant else 0,
        exp=exp,
    )
    token = issue_execution_token(claims)
    return CapabilityExecutionContext(
        execution_token=token,
        company_id=company_id,
        user_id=user_id,
        public_embed_session_id=search_session,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
        session_id=state.session_id,
        task_id=state.task_id,
        context_id=state.context_id,
        channel=context.channel,
        request_id=request_id_value,
        trace_id=context.trace_id,
        durable_execution_branch_id=state.durable_execution_branch_id,
        durable_node_schedule_sequence=state.durable_node_schedule_sequence,
        durable_superstep_sequence=state.durable_superstep_sequence,
        source_node_id=source_node_id,
        source_tool_call_id=source_tool_call_id,
        namespace=namespace,
    )
