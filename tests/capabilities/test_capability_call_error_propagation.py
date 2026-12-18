"""4xx tool-runtime через capability-gateway остаётся ошибкой команды, 5xx — ошибкой peer."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from apps.flows.di import FlowsDi
from apps.flows.realtime.tool_runtime_operations import (
    ToolRuntimeCallPayload,
    op_flows_tool_runtime_call,
)
from apps.flows.src.runners.capability_context import (
    capability_execution_context,
    inherit_execution_context,
)
from apps.flows.src.state import ExecutionState
from apps.sandbox.api.v1.capabilities import call_capability
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
    verify_execution_context,
)
from core.clients.service_client import ServiceClientError
from core.context.capability import capability_context
from core.models.identity_models import User
from core.websocket import WsCommandError


def _http_request() -> Request:
    """Минимальный ASGI Request для прямого вызова endpoint'а: endpoint читает
    только traceparent-заголовки для OTEL-контекста."""
    return Request({"type": "http", "method": "POST", "path": "/", "headers": []})


def _signed_context(
    *,
    user_id: str,
    allowed_capabilities: list[str],
) -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id=user_id,
        flow_id="capability_error_flow",
        branch_id="main",
        session_id="capability_error_flow:ctx",
        task_id="capability-error-task",
        context_id="ctx",
        channel="a2a",
        allowed_capabilities=allowed_capabilities,
        exp=execution_token_exp(300),
    )
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=claims.company_id,
        user_id=claims.user_id,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
    )


def _request(
    context: CapabilityExecutionContext,
    *,
    name: str,
    kwargs: dict[str, str],
) -> CapabilityCallRequest:
    return CapabilityCallRequest(
        context=context,
        name=name,
        kwargs=kwargs,
        state={
            "task_id": context.task_id,
            "context_id": context.context_id,
            "user_id": context.user_id,
            "session_id": context.session_id,
        },
    )


@pytest.mark.asyncio
async def test_call_capability_propagates_invalid_tool_arguments(
    sandbox_di,
    di: FlowsDi,
) -> None:
    _ = di
    context = _signed_context(user_id="test_user", allowed_capabilities=["tools.ask_user"])
    with pytest.raises(WsCommandError) as raised:
        await call_capability(
            sandbox_di,
            _request(context, name="tools.ask_user", kwargs={}),
            _http_request(),
        )

    assert raised.value.code == "ws_invalid_payload"
    assert "ask_user" in raised.value.detail
    assert "arguments failed validation" in raised.value.detail


@pytest.mark.asyncio
async def test_call_capability_keeps_peer_500_as_exception(
    sandbox_di,
    di: FlowsDi,
) -> None:
    _ = di
    context = _signed_context(
        user_id="test_user",
        allowed_capabilities=["tools.hitl_operator_task"],
    )
    with pytest.raises(ServiceClientError) as raised:
        await call_capability(
            sandbox_di,
            _request(
                context,
                name="tools.hitl_operator_task",
                kwargs={
                    "question": "Need a decision",
                    "task_title": "Decision",
                    "assignee_queue": "ops",
                },
            ),
            _http_request(),
        )

    assert raised.value.status_code == 500


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["user_id", "branch_id", "session_id", "task_id", "context_id", "tool_id"])
async def test_nested_tool_enforces_signed_identity_and_target(
    di: FlowsDi, system_user_id: str, unique_id: str, field: str,
) -> None:
    user = await User.get(system_user_id)
    assert user is not None
    context = _signed_context(user_id=system_user_id, allowed_capabilities=["tools.calculator"])
    request = _request(context, name="tools.calculator", kwargs={"expression": "2+2"})
    if field != "tool_id":
        request.state[field] = f"foreign:{unique_id}"
    payload = ToolRuntimeCallPayload(
        context=context, tool_id="ask_user" if field == "tool_id" else "calculator",
        state=request.state, arguments=request.kwargs,
    )
    with pytest.raises(WsCommandError) as raised:
        await op_flows_tool_runtime_call(payload, user=user, di=di)
    assert raised.value.code == "forbidden"


def test_unsigned_namespace_is_rejected() -> None:
    parent = _signed_context(user_id="test_user", allowed_capabilities=["files.read"])
    with pytest.raises(ValueError, match="namespace"):
        verify_execution_context(parent.model_copy(update={"namespace": "foreign"}))


@pytest.mark.asyncio
async def test_nested_execution_preserves_token_and_restores_scope(system_user_id: str) -> None:
    parent = _signed_context(user_id=system_user_id, allowed_capabilities=["tools.example", "files.read"])
    state = ExecutionState(
        task_id=parent.task_id, context_id=parent.context_id, user_id=system_user_id,
        branch_id=parent.branch_id, session_id=parent.session_id,
    )
    async with capability_context(parent):
        with inherit_execution_context(parent):
            assert capability_execution_context(state) is parent
            assert capability_execution_context(state, allowed_capabilities=["files.read"]) is parent
            with pytest.raises(ValueError, match="not allowed"):
                capability_execution_context(state, allowed_capabilities=["files.delete"])
            with pytest.raises(PermissionError, match="signed"):
                capability_execution_context(state.model_copy(update={"user_id": "other"}))
        fresh = capability_execution_context(state, allowed_capabilities=["files.read"])
        assert fresh.execution_token != parent.execution_token
        assert verify_execution_context(fresh).allowed_capabilities == ["files.read"]
