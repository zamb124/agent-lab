"""HITL resume через шину platform:events + flows_worker. Без AsyncMock."""

from __future__ import annotations

import asyncio

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.state.interrupt import HandoffMode, OperatorTaskInterrupt
from core.context import get_context, reset_context, set_context
from core.worktracker.models import UserActor, WorkItem, WorkItemResolution
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state
from tests.flows.hitl_test_harness import hitl_flow_create_payload

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.timeout(180, func_only=True),
]

WORK_ITEMS = "/worktracker/api/v1/work-items"


async def _wait_hitl_resumed(
    di,
    session_id: str,
    *,
    needle: str,
    timeout_sec: float = 60.0,
):
    deadline = asyncio.get_running_loop().time() + timeout_sec
    last_state = None
    while asyncio.get_running_loop().time() < deadline:
        last_state = await di.workflow_runtime.get_state(session_id)
        if (
            last_state is not None
            and last_state.interrupt is None
            and needle in str(last_state.response or "")
        ):
            return last_state
        await asyncio.sleep(0.2)
    raise AssertionError(
        f"HITL session {session_id!r} did not resume with {needle!r}; "
        f"interrupt={getattr(last_state, 'interrupt', None)!r} "
        f"response={getattr(last_state, 'response', None)!r}"
    )


async def _park_real_hitl_flow(
    di,
    unique_id: str,
    *,
    mode: HandoffMode,
    owner_user_id: str,
):
    queue_slug = f"hitl-q-{unique_id}"
    await di.work_item_service.create_queue(
        company_id="system",
        name=f"HITL {unique_id}",
        slug=queue_slug,
        creator=UserActor(user_id=owner_user_id),
    )
    flow_id = f"hitl_resume_{unique_id}"
    await FlowConfig.create_version(
        FlowConfig.model_validate(
            hitl_flow_create_payload(
                flow_id=flow_id, queue_slug=queue_slug, mode=mode
            )
        )
    )
    current = get_context()
    if current is None:
        raise RuntimeError("HITL resume test requires Context")
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="need operator",
        user_id=current.user.user_id,
    )
    flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
    token = set_context(current.model_copy(update={"channel": "a2a"}))
    try:
        parked = await run_flow(di=di, flow=flow, state=state)
    finally:
        reset_context(token)
    assert parked.interrupt is not None
    assert isinstance(parked.interrupt.body, OperatorTaskInterrupt)
    assert parked.interrupt.correlation_id is not None
    item = await WorkItem.any_by_correlation_id(
        "system", str(parked.interrupt.correlation_id)
    )
    assert item is not None
    return parked, item


async def _wait_hitl_interrupt_cleared(
    di,
    session_id: str,
    *,
    timeout_sec: float = 60.0,
):
    deadline = asyncio.get_running_loop().time() + timeout_sec
    last_state = None
    while asyncio.get_running_loop().time() < deadline:
        last_state = await di.workflow_runtime.get_state(session_id)
        if last_state is not None and last_state.interrupt is None:
            return last_state
        await asyncio.sleep(0.2)
    raise AssertionError(
        f"HITL session {session_id!r} did not clear interrupt; "
        f"interrupt={getattr(last_state, 'interrupt', None)!r} "
        f"response={getattr(last_state, 'response', None)!r}"
    )


async def test_single_reply_complete_resumes_via_platform_events(
    app,
    di,
    worktracker_di,
    worktracker_client: AsyncClient,
    unique_id: str,
    system_user_id: str,
) -> None:
    _ = app
    _ = worktracker_di
    parked, item = await _park_real_hitl_flow(
        di,
        unique_id,
        mode=HandoffMode.SINGLE_REPLY,
        owner_user_id=system_user_id,
    )
    reply = f"оператор {unique_id}"
    done = await worktracker_client.post(
        f"{WORK_ITEMS}/{item.work_item_id}/complete",
        json={"resolution_text": reply},
    )
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "done"
    resumed = await _wait_hitl_resumed(di, parked.session_id, needle=reply)
    assert resumed.interrupt is None
    assert resumed.response == reply


async def test_takeover_complete_empty_resumes_via_platform_events(
    app,
    di,
    worktracker_di,
    worktracker_client: AsyncClient,
    unique_id: str,
    system_user_id: str,
) -> None:
    _ = app
    _ = worktracker_di
    parked, item = await _park_real_hitl_flow(
        di,
        unique_id,
        mode=HandoffMode.TAKEOVER,
        owner_user_id=system_user_id,
    )
    done = await worktracker_client.post(
        f"{WORK_ITEMS}/{item.work_item_id}/complete",
        json={"resolution_text": ""},
    )
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "done"
    resumed = await _wait_hitl_interrupt_cleared(di, parked.session_id)
    assert resumed.interrupt is None


@pytest.mark.parametrize("missing", ["context_id", "a2a_task_id", "resolved_by"])
async def test_incomplete_operator_reply_rejected_before_resume(di, unique_id: str, missing: str):
    context = get_context()
    assert context is not None
    binding = {
        "flow_id": "flow", "branch_id": "default", "end_user_id": "customer",
        "session_id": f"flow:{unique_id}", "context_id": unique_id, "a2a_task_id": unique_id,
        "context_data_snapshot": {**context.to_dict(), "channel": "a2a"},
    }
    operator = UserActor(user_id="operator")
    if missing == "resolved_by":
        operator = None
    else:
        del binding[missing]
    with pytest.raises(ValueError, match=missing):
        await di.node_constructor.hitl_work_item_service.resume_from_completion(
            work_item_id=unique_id, binding=binding,
            resolution=WorkItemResolution(text="done", resolved_by=operator),
        )
