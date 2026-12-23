"""SendMessage / GetTask / CancelTask / ListTasks conformance."""

from __future__ import annotations

import uuid

import pytest

from core.a2a.methods import (
    CANCEL_TASK,
    GET_TASK,
    LIST_TASKS,
    SEND_MESSAGE,
    SEND_STREAMING_MESSAGE,
    SUBSCRIBE_TO_TASK,
)
from tests.flows._a2a_v1 import a2a_headers, a2a_rpc, a2a_text_message
from tests.flows.a2a_conformance.helpers.rpc import (
    parse_sse_results,
    post_rpc,
    rpc_url,
    send_message,
    wait_for_task,
)
from tests.flows.a2a_conformance.helpers.schema import assert_valid_task

pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq, pytest.mark.timeout(90, func_only=True)]


@pytest.mark.sandbox_vm
async def test_send_message_returns_valid_task(client, unique_id: str, echo_flow: str) -> None:
    context_id = f"ctx-{unique_id}"
    task = await send_message(client, echo_flow, f"hello-{unique_id}", context_id=context_id)
    assert task["contextId"] == context_id
    task_id = task["id"]
    final = await wait_for_task(client, echo_flow, task_id, history_length=10)
    assert final["status"]["state"] == "TASK_STATE_COMPLETED"


async def test_get_task_not_found_error_code(client, echo_flow: str) -> None:
    envelope = await post_rpc(client, echo_flow, GET_TASK, {"id": f"missing-{uuid.uuid4().hex}"})
    assert envelope["error"]["code"] == -32001


@pytest.mark.sandbox_vm
async def test_cancel_task(client, unique_id: str, echo_flow: str) -> None:
    task = await send_message(
        client,
        echo_flow,
        "cancel-me",
        context_id=f"ctx-cancel-{unique_id}",
        configuration={"returnImmediately": True},
    )
    task_id = task["id"]
    envelope = await post_rpc(client, echo_flow, CANCEL_TASK, {"id": task_id})
    if "result" in envelope:
        _ = assert_valid_task(envelope["result"])
        state = envelope["result"]["status"]["state"]
        assert state == "TASK_STATE_CANCELED"
    else:
        # Already terminal → TaskNotCancelable (-32002) is also valid.
        assert envelope["error"]["code"] == -32002


@pytest.mark.sandbox_vm
async def test_list_tasks_returns_page(client, unique_id: str, echo_flow: str) -> None:
    context_id = f"ctx-list-{unique_id}"
    first = await send_message(client, echo_flow, "first", context_id=context_id)
    second = await send_message(client, echo_flow, "second", context_id=context_id)
    boundary = second["status"]["timestamp"]
    assert first["status"]["timestamp"] != boundary
    for scope in ({}, {"contextId": context_id}):
        page = await post_rpc(
            client,
            echo_flow,
            LIST_TASKS,
            {**scope, "pageSize": 1, "statusTimestampAfter": boundary},
        )
        result = page["result"]
        assert result["totalSize"] == 1
        assert result["nextPageToken"] == ""
        assert [item["id"] for item in result["tasks"]] == [second["id"]]
        assert result["tasks"][0]["status"]["timestamp"] == boundary
    future = await post_rpc(
        client, echo_flow, LIST_TASKS, {"statusTimestampAfter": "9999-01-01T00:00:00Z"}
    )
    assert future["result"]["totalSize"] == 0
    assert future["result"]["tasks"] == []


@pytest.mark.sandbox_vm
async def test_send_message_return_immediately(client, unique_id: str, echo_flow: str) -> None:
    """configuration.returnImmediately=true → SUBMITTED without waiting for terminal."""
    task = await send_message(
        client,
        echo_flow,
        "immediate",
        context_id=f"ctx-imm-{unique_id}",
        configuration={"returnImmediately": True},
    )
    assert task["status"]["state"] == "TASK_STATE_SUBMITTED"
    final = await wait_for_task(client, echo_flow, task["id"], history_length=10)
    assert final["status"]["state"] == "TASK_STATE_COMPLETED"


@pytest.mark.parametrize("method", [SEND_MESSAGE, SEND_STREAMING_MESSAGE, GET_TASK, LIST_TASKS])
@pytest.mark.sandbox_vm
async def test_history_limit_is_response_only(client, unique_id: str, echo_flow: str, method: str) -> None:
    context_id = f"ctx-{unique_id}"
    if method == SEND_STREAMING_MESSAGE:
        response = await client.post(
            rpc_url(echo_flow),
            headers=a2a_headers(),
            json=a2a_rpc(
                method,
                {
                    "message": a2a_text_message("hello", context_id=context_id),
                    "configuration": {"historyLength": 0},
                },
            ),
        )
        frames = parse_sse_results(response.text)
        task = frames[0]["result"]["task"]
    else:
        task = await send_message(
            client,
            echo_flow,
            "hello",
            context_id=context_id,
            configuration={"historyLength": 0} if method == SEND_MESSAGE else None,
        )
        if method == GET_TASK:
            task = (
                await post_rpc(client, echo_flow, method, {"id": task["id"], "historyLength": 0})
            )["result"]
        elif method == LIST_TASKS:
            page = await post_rpc(
                client, echo_flow, method, {"contextId": context_id, "historyLength": 0}
            )
            task = page["result"]["tasks"][0]
    assert task.get("history", []) == []
    full = (await post_rpc(client, echo_flow, GET_TASK, {"id": task["id"]}))["result"]
    assert full["history"][0]["parts"][0]["text"] == "hello"
    recent = await post_rpc(client, echo_flow, GET_TASK, {"id": task["id"], "historyLength": 1})
    assert recent["result"]["history"] == full["history"][-1:]


async def test_list_tasks_empty_page_has_required_fields(client, unique_id: str, echo_flow: str) -> None:
    page = await post_rpc(client, echo_flow, LIST_TASKS, {"contextId": f"ctx-{unique_id}"})
    assert page["result"] == {"tasks": [], "nextPageToken": "", "pageSize": 50, "totalSize": 0}


@pytest.mark.parametrize(
    ("method", "params", "code"),
    [
        (SUBSCRIBE_TO_TASK, {"id": "absent-task"}, -32001),
        (
            SEND_STREAMING_MESSAGE,
            {"message": a2a_text_message("test"), "configuration": {"historyLength": -1}},
            -32602,
        ),
        (SEND_STREAMING_MESSAGE, {"message": {"kind": "message"}}, -32602),
        (SEND_STREAMING_MESSAGE, {}, -32602),
    ],
)
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_stream_error_is_one_rpc_frame(client, echo_flow: str, method, params, code):
    response = await client.post(
        rpc_url(echo_flow),
        headers=a2a_headers({"Accept": "text/event-stream"}),
        json=a2a_rpc(method, params, rpc_id=42),
    )
    assert "text/event-stream" in response.headers["content-type"], response.text
    (frame,) = parse_sse_results(response.text)
    assert frame["id"] == 42
    assert frame["error"]["code"] == code
