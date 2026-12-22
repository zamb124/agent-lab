"""Cross-service revocation and atomic limits with signed invocations and real Redis."""

import asyncio
import time
from uuid import uuid4

import pytest
from httpx2 import AsyncClient

from apps.flows.realtime.tool_runtime_operations import (
    ToolRuntimeCallPayload,
    op_flows_tool_runtime_call,
)
from apps.flows.src.runners.capability_context import (
    capability_execution_context,
    inherit_execution_context,
)
from apps.flows.src.runtime.exception_policy import should_absorb_exception
from apps.flows.src.state.cancellation import (
    CancellationToken,
    FlowCancelled,
    check_cancellation,
    set_cancellation_token,
)
from apps.flows.src.state.flow_deadline import node_deadline
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    issue_execution_token,
    verify_execution_context,
)
from core.capabilities.cancellation import TaskCancellation
from core.capabilities.codegen import CODEGEN_MAX_GATEWAY_CALLS
from core.capabilities.models import FLOW_EXECUTION_MAX_SECONDS, SANDBOX_CAPABILITY_CALL_PATH
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClientError
from core.context import get_context
from core.context.capability import capability_context
from core.identity.company_membership import remove_company_membership
from core.models.identity_models import User
from tests.core.files.corpus.e2e_helpers import bind_persisted_user
from tests.fixtures.auth import seed_membership
from tests.flows.fixtures.state import workflow_state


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
async def test_parallel_calls_and_refreshed_tokens_share_budget(sandbox_client, system_user_id, unique_id):
    original = _context(system_user_id, unique_id, max_calls=3)
    assert (await sandbox_client.call(_read(original))).result == 42
    refreshed = _resign(original, max_calls=100, seconds=600)
    assert original.execution_token != refreshed.execution_token
    results = await asyncio.gather(*(sandbox_client.call(_read(refreshed)) for _ in range(12)), return_exceptions=True)
    assert sum(isinstance(item, ServiceClientError) and item.status_code == 403 for item in results) == 10
    assert [item.result for item in results if not isinstance(item, BaseException)] == [42, 42]
    with pytest.raises(ServiceClientError) as denied:
        await sandbox_client.call(_read(_resign(original, max_calls=0)))
    assert denied.value.status_code == 403 and "max_calls" in (denied.value.response_text or "")
    assert (await sandbox_client.call(_read(_context(system_user_id, unique_id + "-other")))).result == 42


@pytest.mark.asyncio
async def test_reissue_does_not_extend_deadline(sandbox_client, system_user_id, unique_id):
    context = _resign(_context(system_user_id, unique_id), max_calls=4, seconds=3)
    assert (await sandbox_client.call(_read(context))).result == 42
    refreshed = _resign(context, max_calls=0, seconds=900)
    await asyncio.sleep(3)
    with pytest.raises(ServiceClientError) as rejected:
        await sandbox_client.call(_read(refreshed))
    assert rejected.value.status_code == 409
    assert "deadline" in (rejected.value.response_text or "")


@pytest.mark.asyncio
async def test_cancel_reaches_gateway_and_final_tool(di, sandbox_client, unique_id, system_user_id):
    context = _context(system_user_id, unique_id)
    token = CancellationToken(context.task_id, di.redis_client)
    assert (await sandbox_client.call(_read(context))).result == 42
    await token.cancel()
    try:
        assert await di.redis_client.ttl(token.marker.key) >= FLOW_EXECUTION_MAX_SECONDS
        assert not await TaskCancellation("other-company", context.task_id, di.redis_client).is_cancelled()
        with pytest.raises(ServiceClientError) as cancelled:
            await sandbox_client.call(_read(_resign(context, max_calls=0, seconds=600)))
        with pytest.raises(ServiceClientError) as rejected:
            await sandbox_client.call(CapabilityCallRequest(
                context=context, name="sandbox.codegen", kwargs={"task": "Never call the model"},
            ))
        assert cancelled.value.status_code == rejected.value.status_code == 409
        user = await User.get(system_user_id)
        assert user is not None
        with pytest.raises(ServiceClientError) as blocked:
            await op_flows_tool_runtime_call(
                ToolRuntimeCallPayload(
                    context=context,
                    tool_id="calculator",
                    arguments={"expression": "2+2"},
                    state=workflow_state(
                        flow_id="budget", unique_id=unique_id, user_id=system_user_id
                    ).model_dump(mode="json"),
                ),
                user=user,
                di=di,
            )
        assert blocked.value.status_code == 409
    finally:
        await token.cleanup()


@pytest.mark.asyncio
async def test_expired_budget_never_starts_operation(sandbox_client, unique_id, system_user_id):
    expired = _resign(_context(system_user_id, unique_id), max_calls=1, seconds=-1)
    with pytest.raises(ServiceClientError) as rejected:
        await sandbox_client.call(_read(expired))
    assert rejected.value.status_code == 403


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
async def test_membership_revocation_stops_active_execution(frontend_di, sandbox_client, unique_id):
    authz = frontend_di.authz_service
    company, user, company_id = await seed_membership(authz, unique_id)
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id, user_id=user.user_id, flow_id="budget", branch_id="main",
        task_id=unique_id, session_id=f"budget:{unique_id}", context_id=unique_id, channel="a2a",
        exp=int(time.time()) + 60, allowed_capabilities=["state.get_nested"],
    )
    context = CapabilityExecutionContext(
        execution_token=issue_execution_token(claims), company_id=company_id, user_id=user.user_id,
        flow_id=claims.flow_id, branch_id=claims.branch_id, session_id=claims.session_id,
        context_id=claims.context_id, task_id=claims.task_id, channel=claims.channel,
    )
    assert (await sandbox_client.call(_read(context))).result == 42
    previous = get_context()
    async with capability_context(context) as active:
        assert active.user.user_id == user.user_id
        assert active.host == ""
        assert active.active_company is not None and active.active_company.company_id == company_id
    assert get_context() is previous

    await remove_company_membership(authz=authz, company=company, user=user, allow_empty_companies=True)
    with pytest.raises(ServiceClientError) as revoked:
        await sandbox_client.call(_read(context))
    assert revoked.value.status_code == 403
    with pytest.raises(PermissionError, match="membership revoked"):
        async with capability_context(context):
            pytest.fail("revoked actor reached capability")
    assert get_context() is previous

@pytest.mark.asyncio
async def test_graph_request_is_single_use_and_shares_the_sdk_budget(
    sandbox_services, sandbox_client, system_user_id, unique_id,
):
    context = _context(system_user_id, unique_id, max_calls=2)
    request = CapabilityCallRequest(context=context, name="tools.calculator", kwargs={"expression": "2+2"})
    packet = SandboxClient._signed_tool(request, uuid4())
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False, timeout=15) as client:
        responses = await asyncio.gather(*(
            client.post(SANDBOX_CAPABILITY_CALL_PATH, json=packet) for _ in range(8)
        ))
        assert sorted(response.status_code for response in responses) == [200] + [409] * 7
        assert next(response for response in responses if response.status_code == 200).json()["result"] == "Результат: 4"
        assert all("already admitted" in response.text for response in responses if response.status_code == 409)
        assert (await sandbox_client.call(_read(context))).result == 42
        with pytest.raises(ServiceClientError) as denied:
            await sandbox_client.run_tool(request, timeout=10)
        assert denied.value.status_code == 403 and "max_calls" in (denied.value.response_text or "")


@pytest.mark.asyncio
async def test_cancelled_graph_action_cannot_change_live_state(di, system_user_id, unique_id):
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="budget", unique_id=unique_id, user_id=system_user_id)
    tool = await di.tool_registry.materialize({"tool_id": "reason"})
    args = {"observation": "a", "analysis": "b", "plan": "c", "next_action": "d"}
    token = CancellationToken(state.task_id, di.redis_client)
    await token.cancel()
    try:
        with pytest.raises(ServiceClientError) as cancelled:
            await tool.run(args, state)
        assert cancelled.value.status_code == 409
        assert not state.reasoning_history
    finally:
        await token.cleanup()
    await tool.run(args, state)
    assert state.reasoning_history == [args]


@pytest.mark.asyncio
async def test_file_tool_uses_one_grant_and_one_budget_slot(di, frontend_di, system_user_id, unique_id):
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="budget", unique_id=unique_id, user_id=system_user_id)
    tool = await di.tool_registry.materialize({"tool_id": "create_file"})
    context = _resign(capability_execution_context(state, allowed_capabilities=["tools.create_file"]), max_calls=1)
    args = {"content": "only once", "original_name": f"note_{unique_id}.md", "content_mode": "raw"}
    with inherit_execution_context(context):
        result = await tool.run(args, state)
        assert [ref.file_id for ref in state.files] == [result["file_id"]]
        assert await frontend_di.files_service.get(result["file_id"]) is not None
        with pytest.raises(ServiceClientError) as denied:
            await tool.run(args, state)
    assert denied.value.status_code == 403 and "max_calls" in (denied.value.response_text or "")
    assert len(state.files) == 1
