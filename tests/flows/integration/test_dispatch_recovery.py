"""Реальный TaskIQ, кодовая нода и HTTP A2A без подмен транспорта и модели."""

import asyncio

import pytest
from httpx2 import AsyncClient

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
        assert first["result"]["task"]["status"]["state"] == "TASK_STATE_COMPLETED"
        second = await post_rpc(client, flow_id, SEND_MESSAGE, {"message": message})
        assert second["result"] == first["result"]
        message["parts"] = [{"text": "changed"}]
        conflict = await post_rpc(client, flow_id, SEND_MESSAGE, {"message": message})
        assert conflict["error"]["code"] == -32602
    finally:
        await delete_flow(client, flow_id)


@pytest.mark.parametrize("branch", ["absent", "  ", 17])
async def test_unknown_branch_never_stages_turn(client, unique_id: str, branch: str | int) -> None:
    flow_id = f"branch_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        message = a2a_text_message("hello", task_id=f"turn-{unique_id}", context_id=unique_id)
        response = await post_rpc(
            client, flow_id, SEND_MESSAGE, {"message": message, "metadata": {"branch": branch}},
        )
        assert response["error"]["code"] == -32602
        assert not await FlowDispatch.objects.filter(task_id=message["taskId"]).exists()
    finally:
        await delete_flow(client, flow_id)


@pytest.mark.parametrize("delivery", ["task", "statusUpdate", "immediate"])
async def test_remote_push_resumes_once_through_worker(
    client, unique_id: str, remote_flow_server, taskiq_worker, delivery: str
) -> None:
    """Real HTTP push, duplicate delivery and TaskIQ resume of the same A2A task."""
    flow_id = f"remote_push_{unique_id}"
    created = await client.post("/flows/api/v1/flows/", json={
        "flow_id": flow_id,
        "name": "Remote push",
        "entry": "remote",
        "nodes": {"remote": {
            "node_type": "remote_flow", "url": remote_flow_server["url"],
            "headers": {"X-Agent-Run": unique_id},
        }},
        "edges": [{"from_node": "remote", "to_node": None}],
    })
    assert created.status_code == 200, created.text
    message = a2a_text_message("hello", context_id=unique_id)
    remote_flow_server["terminal"].update({
        "status": {"state": "TASK_STATE_COMPLETED"},
        "artifacts": [{"artifactId": "answer", "name": "response", "parts": [{"text": "reply"}]}],
    })
    if delivery == "immediate":
        remote_flow_server["immediate"].set()
    turn = asyncio.create_task(post_rpc(client, flow_id, SEND_MESSAGE, {"message": message}))
    try:
        async with asyncio.timeout(TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS):
            await remote_flow_server["submitted"].wait()
            params = remote_flow_server["received"][0]["params"]
            push = params["configuration"]["taskPushNotificationConfig"]
            remote_message = params["message"]
            task = remote_flow_server["terminal"]
            task["id"] = "remote-" + remote_message["messageId"]
            task["contextId"] = remote_message["contextId"]
            if delivery != "immediate":
                payload = {"task": task} if delivery == "task" else {"statusUpdate": {
                    "taskId": task["id"], "contextId": task["contextId"], "status": task["status"],
                }}
                async with AsyncClient(trust_env=False) as http:
                    for _ in range(2):
                        result = await http.post(
                            push["url"], headers={"Authorization": f"Bearer {push['token']}"},
                            json=payload,
                        )
                        assert result.status_code == 200, result.text
            answer = await turn
        assert answer["result"]["task"]["status"]["state"] == "TASK_STATE_COMPLETED", answer
        replies = [
            a for a in answer["result"]["task"]["artifacts"] if a["artifactId"] == "remote:remote:answer"
        ]
        assert len(replies) == 1
        assert replies[0]["parts"] == [{"text": "reply"}]
        assert len(remote_flow_server["received"]) == 1
        assert len(remote_flow_server["lookups"]) == (1 if delivery == "statusUpdate" else 0)
        for headers in remote_flow_server["headers"] + remote_flow_server["lookups"]:
            assert headers["X-Agent-Run"] == unique_id
            assert "Authorization" not in headers
            assert "X-Company-Id" not in headers
    finally:
        if not turn.done():
            turn.cancel()
            await asyncio.gather(turn, return_exceptions=True)
        await delete_flow(client, flow_id)
