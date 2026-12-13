"""Реальный TaskIQ, кодовая нода и HTTP A2A без подмен транспорта и модели."""

import asyncio

import pytest

from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from apps.flows.src.tasks.dispatch import deliver
from core.a2a.methods import SEND_MESSAGE
from core.context import require_context
from tests.fixtures.taskiq_timeouts import TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS
from tests.flows._a2a_v1 import a2a_text_message
from tests.flows.a2a_conformance.helpers.flows import create_echo_flow, delete_flow
from tests.flows.a2a_conformance.helpers.rpc import post_rpc

pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq, pytest.mark.no_test_doubles]


async def test_two_broker_deliveries_execute_one_turn(client, unique_id: str, taskiq_worker) -> None:
    flow_id = f"delivery_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        ctx = require_context()
        assert ctx.active_company is not None
        message = a2a_text_message("delivery", task_id=f"t-{unique_id}", context_id=unique_id)
        run = FlowRun(
            session_id=f"{flow_id}:{unique_id}", flow_id=flow_id, task_id=message["taskId"],
            context_id=unique_id, user_id=ctx.user.user_id, content="delivery",
            message=message, context_data=ctx.to_dict(), background_kind="flow_task",
        )
        _, _, dispatch = await FlowDispatch.accept_turn(run, company_id=ctx.active_company.company_id)
        assert dispatch is not None
        jobs = await asyncio.gather(deliver(dispatch), deliver(dispatch))
        results = await asyncio.gather(*(
            job.wait_result(timeout=TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS) for job in jobs
        ))
        assert all(not result.is_err for result in results), [result.error for result in results]
        values = [result.return_value for result in results]
        assert values.count({"accepted": False}) == 1
        assert [value["response"] for value in values if "response" in value] == ["ECHO:delivery"]
    finally:
        await delete_flow(client, flow_id)


async def test_same_turn_replayed_over_http_returns_existing_task(client, unique_id: str) -> None:
    flow_id = f"retry_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        message = a2a_text_message("once", task_id=f"turn-{unique_id}", context_id=unique_id)
        first = await post_rpc(client, flow_id, SEND_MESSAGE, {"message": message})
        assert first["result"]["status"]["state"] == "TASK_STATE_COMPLETED"
        second = await post_rpc(client, flow_id, SEND_MESSAGE, {"message": message})
        assert second["result"] == first["result"]
        message["parts"] = [{"text": "changed"}]
        conflict = await post_rpc(client, flow_id, SEND_MESSAGE, {"message": message})
        assert conflict["error"]["code"] == -32602
    finally:
        await delete_flow(client, flow_id)
