"""Cross-service revocation and atomic limits with signed invocations and real Redis."""

import asyncio
import time

import pytest

from apps.flows.realtime.tool_runtime_operations import (
    ToolRuntimeCallPayload,
    op_flows_tool_runtime_call,
)
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.runtime.exception_policy import should_absorb_exception
from apps.flows.src.state.cancellation import (
    CancellationToken,
    FlowCancelled,
    check_cancellation,
    set_cancellation_token,
)
from apps.flows.src.state.flow_deadline import node_deadline
from apps.sandbox.api.v1.capabilities import call_capability
from apps.sandbox.capability.services.execution_budget import (
    ExecutionBudget,
    ExecutionDeadlineExceeded,
)
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    issue_execution_token,
    verify_execution_context,
)
from core.capabilities.cancellation import ExecutionCancelled, TaskCancellation
from core.capabilities.codegen import CODEGEN_MAX_GATEWAY_CALLS
from core.capabilities.models import FLOW_EXECUTION_MAX_SECONDS
from core.context import get_context
from core.context.capability import capability_context
from core.identity.company_membership import remove_company_membership
from core.models.identity_models import User
from core.websocket import WsCommandError
from tests.capabilities.test_capability_call_error_propagation import _http_request
from tests.core.authz.test_membership_revocation import _seed_membership
from tests.core.files.corpus.e2e_helpers import bind_persisted_user
from tests.flows.durable_runtime_harness import workflow_state


def _context(user_id: str, task: str, *, max_calls: int = 0) -> CapabilityExecutionContext:
    bind_persisted_user(user_id)
    state = workflow_state(flow_id="budget", unique_id=task, user_id=user_id)
    context = capability_execution_context(
        state, allowed_capabilities=["sandbox.codegen", "state.get_nested", "tools.calculator"],
    )
    return _resign(context, max_calls=max_calls)


def _resign(context: CapabilityExecutionContext, *, max_calls: int, seconds: int = 240) -> CapabilityExecutionContext:
    claims = verify_execution_context(context)
    claims.exp = int(time.time()) + seconds
    claims.max_calls = max_calls
    claims.request_id = f"request-{seconds}-{max_calls}"
    return context.model_copy(update={
        "execution_token": issue_execution_token(claims), "request_id": claims.request_id,
    })


def _read(context: CapabilityExecutionContext) -> CapabilityCallRequest:
    return CapabilityCallRequest(
        context=context, name="state.get_nested", kwargs={"path": "value"}, state={"value": 42},
    )


@pytest.mark.asyncio
async def test_parallel_calls_and_refreshed_tokens_share_budget(sandbox_di, system_user_id, unique_id):
    registry = sandbox_di.capability_registry
    original = _context(system_user_id, unique_id, max_calls=3)
    assert (await registry.call(_read(original))).result == 42
    refreshed = _resign(original, max_calls=100, seconds=600)
    assert original.execution_token != refreshed.execution_token
    results = await asyncio.gather(*(registry.call(_read(refreshed)) for _ in range(12)), return_exceptions=True)
    assert sum(isinstance(item, PermissionError) for item in results) == 10
    assert [item.result for item in results if not isinstance(item, BaseException)] == [42, 42]
    with pytest.raises(PermissionError, match="max_calls"):
        await registry.call(_read(_resign(original, max_calls=0)))
    assert (await registry.call(_read(_context(system_user_id, unique_id + "-other")))).result == 42


@pytest.mark.asyncio
async def test_reissue_does_not_extend_deadline(di, system_user_id, unique_id):
    context = _context(system_user_id, unique_id)
    first = await ExecutionBudget.admit(di.redis_client, _read(context), verify_execution_context(context))
    refreshed = _resign(context, max_calls=0, seconds=900)
    second = await ExecutionBudget.admit(di.redis_client, _read(refreshed), verify_execution_context(refreshed))
    assert first.deadline == second.deadline == verify_execution_context(context).exp


@pytest.mark.asyncio
async def test_cancel_reaches_gateway_and_final_tool(di, sandbox_di, unique_id, system_user_id):
    context = _context(system_user_id, unique_id)
    token = CancellationToken(context.task_id, di.redis_client)
    assert (await sandbox_di.capability_registry.call(_read(context))).result == 42
    await token.cancel()
    try:
        assert await di.redis_client.ttl(token.marker.key) >= FLOW_EXECUTION_MAX_SECONDS
        assert not await TaskCancellation("other-company", context.task_id, di.redis_client).is_cancelled()
        with pytest.raises(ExecutionCancelled):
            await sandbox_di.capability_registry.call(_read(_resign(context, max_calls=0, seconds=600)))
        with pytest.raises(WsCommandError) as rejected:
            await call_capability(sandbox_di, CapabilityCallRequest(
                context=context, name="sandbox.codegen", kwargs={"task": "Never call the model"},
            ), _http_request())
        assert rejected.value.code == "conflict"
        user = await User.get(system_user_id)
        assert user is not None
        with pytest.raises(WsCommandError) as blocked:
            await op_flows_tool_runtime_call(ToolRuntimeCallPayload(
                context=context, tool_id="calculator", arguments={"expression": "2+2"},
                state=workflow_state(flow_id="budget", unique_id=unique_id, user_id=system_user_id).model_dump(mode="json"),
            ), user=user, di=di)
        assert blocked.value.code == "conflict"
    finally:
        await token.cleanup()


@pytest.mark.asyncio
async def test_cancel_during_wait_releases_operation(di, system_user_id, unique_id):
    context = _context(system_user_id, unique_id)
    budget = await ExecutionBudget.admit(di.redis_client, _read(context), verify_execution_context(context))
    token = CancellationToken(context.task_id, di.redis_client)
    started, released = asyncio.Event(), asyncio.Event()

    async def operation() -> None:
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            released.set()

    async with asyncio.timeout(5):
        pending = asyncio.create_task(budget.run(operation))
        try:
            await started.wait()
            await token.cancel()
            with pytest.raises(ExecutionCancelled):
                await pending
            assert released.is_set()
        finally:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
            await token.cleanup()


@pytest.mark.asyncio
async def test_expired_budget_never_starts_operation(di, unique_id, system_user_id):
    context = _context(system_user_id, unique_id)
    marker = TaskCancellation(context.company_id, context.task_id, di.redis_client)
    expired = ExecutionBudget(marker, int(time.time()) - 1, system_user_id)
    with pytest.raises(ExecutionDeadlineExceeded):
        await expired.run(marker.cancel)
    assert not await marker.is_cancelled()


@pytest.mark.asyncio
async def test_flow_and_nested_node_bound_codegen_expiry(di, system_user_id, unique_id):
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="budget", unique_id=unique_id, user_id=system_user_id)
    state.flow_deadline_monotonic = time.monotonic() + 90

    def remaining() -> float:
        context = capability_execution_context(state, allowed_capabilities=["sandbox.codegen"], lifetime_seconds=600)
        claims = verify_execution_context(context)
        assert claims.max_calls == CODEGEN_MAX_GATEWAY_CALLS
        return claims.exp - time.time()

    with node_deadline(30):
        with node_deadline(120):
            assert 25 < remaining() <= 30
        with node_deadline(10):
            assert 5 < remaining() <= 10
        assert 25 < remaining() <= 30
    assert 85 < remaining() <= 90
    state.flow_deadline_monotonic = time.monotonic() - 1
    with pytest.raises(TimeoutError):
        remaining()


@pytest.mark.asyncio
async def test_cancel_bypasses_stream_cache_and_exception_policy(di, unique_id):
    token = CancellationToken(unique_id, di.redis_client, check_interval=60)
    set_cancellation_token(token)
    try:
        await check_cancellation()
        await token.marker.cancel()
        with pytest.raises(FlowCancelled) as cancelled:
            await check_cancellation(refresh=True)
        assert not should_absorb_exception(cancelled.value, enabled=True, allow_types=[])
    finally:
        set_cancellation_token(None)
        await token.cleanup()


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_membership_revocation_stops_active_execution(frontend_di, unique_id):
    authz = frontend_di.authz_service
    company, user, company_id = await _seed_membership(authz, unique_id)
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id, user_id=user.user_id, flow_id="budget", branch_id="main",
        task_id=unique_id, session_id=f"budget:{unique_id}", context_id=unique_id, channel="a2a",
        exp=int(time.time()) + 60, allowed_capabilities=["sandbox.codegen"],
    )
    context = CapabilityExecutionContext(
        execution_token=issue_execution_token(claims), company_id=company_id, user_id=user.user_id,
        flow_id=claims.flow_id, branch_id=claims.branch_id, session_id=claims.session_id,
        context_id=claims.context_id, task_id=claims.task_id, channel=claims.channel,
    )
    request = CapabilityCallRequest(context=context, name="sandbox.codegen")
    budget = await ExecutionBudget.admit(frontend_di.redis_client, request, verify_execution_context(context))
    previous = get_context()
    async with capability_context(context) as active:
        assert active.user.user_id == user.user_id
        assert active.active_company is not None and active.active_company.company_id == company_id
    assert get_context() is previous

    async def remove_during_execution() -> None:
        await remove_company_membership(
            authz=authz, company=company, user=user, allow_empty_companies=True,
        )
        await asyncio.Event().wait()

    async with asyncio.timeout(15):
        with pytest.raises(PermissionError, match="membership revoked"):
            await budget.run(remove_during_execution)
    with pytest.raises(PermissionError, match="membership revoked"):
        async with capability_context(context):
            pytest.fail("revoked actor reached capability")
    assert get_context() is previous
