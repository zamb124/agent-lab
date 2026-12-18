"""SendMessage / GetTask / CancelTask / ListTasks conformance."""

from __future__ import annotations

import asyncio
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
from tests.flows.a2a_conformance.helpers.flows import create_echo_flow, delete_flow
from tests.flows.a2a_conformance.helpers.rpc import (
    parse_sse_results,
    post_rpc,
    rpc_url,
    send_message,
)
from tests.flows.a2a_conformance.helpers.schema import assert_valid_task

pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq, pytest.mark.timeout(90, func_only=True)]


async def _wait_completed(client, flow_id: str, task_id: str) -> dict:
    for _ in range(40):
        envelope = await post_rpc(client, flow_id, GET_TASK, {"id": task_id, "historyLength": 10})
        if "error" in envelope:
            await asyncio.sleep(0.25)
            continue
        task = envelope["result"]
        if isinstance(task, dict):
            _ = assert_valid_task(task)
            state = task.get("status", {}).get("state")
            if state in {
                "TASK_STATE_COMPLETED",
                "TASK_STATE_FAILED",
                "TASK_STATE_INPUT_REQUIRED",
            }:
                return task
        await asyncio.sleep(0.25)
    raise AssertionError(f"task {task_id} did not complete")


async def test_send_message_returns_valid_task(client, unique_id: str) -> None:
    flow_id = f"a2a_conf_send_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        context_id = f"ctx-{unique_id}"
        task = await send_message(client, flow_id, f"hello-{unique_id}", context_id=context_id)
        assert task["contextId"] == context_id
        task_id = task["id"]
        final = await _wait_completed(client, flow_id, task_id)
        assert final["status"]["state"] == "TASK_STATE_COMPLETED"
    finally:
        await delete_flow(client, flow_id)


async def test_get_task_not_found_error_code(client, unique_id: str) -> None:
    flow_id = f"a2a_conf_get404_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        envelope = await post_rpc(client, flow_id, GET_TASK, {"id": f"missing-{uuid.uuid4().hex}"})
        assert envelope["error"]["code"] == -32001
    finally:
        await delete_flow(client, flow_id)


async def test_cancel_task(client, unique_id: str) -> None:
    flow_id = f"a2a_conf_cancel_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        task = await send_message(
            client,
            flow_id,
            "cancel-me",
            context_id=f"ctx-cancel-{unique_id}",
            configuration={"returnImmediately": True},
        )
        task_id = task["id"]
        envelope = await post_rpc(client, flow_id, CANCEL_TASK, {"id": task_id})
        if "result" in envelope:
            _ = assert_valid_task(envelope["result"])
            state = envelope["result"]["status"]["state"]
            assert state == "TASK_STATE_CANCELED"
        else:
            # Already terminal → TaskNotCancelable (-32002) is also valid.
            assert envelope["error"]["code"] == -32002
    finally:
        await delete_flow(client, flow_id)


async def test_list_tasks_returns_page(client, unique_id: str) -> None:
    flow_id = f"a2a_conf_list_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        context_id = f"ctx-list-{unique_id}"
        first = await send_message(client, flow_id, "first", context_id=context_id)
        second = await send_message(client, flow_id, "second", context_id=context_id)
        boundary = second["status"]["timestamp"]
        assert first["status"]["timestamp"] != boundary
        for scope in ({}, {"contextId": context_id}):
            page = await post_rpc(
                client,
                flow_id,
                LIST_TASKS,
                {**scope, "pageSize": 1, "statusTimestampAfter": boundary},
            )
            result = page["result"]
            assert result["totalSize"] == 1
            assert result["nextPageToken"] == ""
            assert [item["id"] for item in result["tasks"]] == [second["id"]]
            assert result["tasks"][0]["status"]["timestamp"] == boundary
        future = await post_rpc(
            client, flow_id, LIST_TASKS, {"statusTimestampAfter": "9999-01-01T00:00:00Z"}
        )
        assert future["result"]["totalSize"] == 0
        assert future["result"]["tasks"] == []
    finally:
        await delete_flow(client, flow_id)


async def test_send_message_return_immediately(client, unique_id: str) -> None:
    """configuration.returnImmediately=true → SUBMITTED without waiting for terminal."""
    flow_id = f"a2a_conf_imm_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        task = await send_message(
            client,
            flow_id,
            "immediate",
            context_id=f"ctx-imm-{unique_id}",
            configuration={"returnImmediately": True},
        )
        assert task["status"]["state"] == "TASK_STATE_SUBMITTED"
        final = await _wait_completed(client, flow_id, task["id"])
        assert final["status"]["state"] == "TASK_STATE_COMPLETED"
    finally:
        await delete_flow(client, flow_id)


@pytest.mark.parametrize("method", [SEND_MESSAGE, SEND_STREAMING_MESSAGE, GET_TASK, LIST_TASKS])
async def test_history_limit_is_response_only(client, unique_id: str, method: str) -> None:
    flow_id = f"a2a_history_{unique_id}"
    context_id = f"ctx-{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        if method == SEND_STREAMING_MESSAGE:
            response = await client.post(
                rpc_url(flow_id),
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
                flow_id,
                "hello",
                context_id=context_id,
                configuration={"historyLength": 0} if method == SEND_MESSAGE else None,
            )
            if method == GET_TASK:
                task = (
                    await post_rpc(client, flow_id, method, {"id": task["id"], "historyLength": 0})
                )["result"]
            elif method == LIST_TASKS:
                page = await post_rpc(
                    client, flow_id, method, {"contextId": context_id, "historyLength": 0}
                )
                task = page["result"]["tasks"][0]
        assert task.get("history", []) == []
        full = (await post_rpc(client, flow_id, GET_TASK, {"id": task["id"]}))["result"]
        assert full["history"][0]["parts"][0]["text"] == "hello"
        recent = await post_rpc(client, flow_id, GET_TASK, {"id": task["id"], "historyLength": 1})
        assert recent["result"]["history"] == full["history"][-1:]
    finally:
        await delete_flow(client, flow_id)


async def test_list_tasks_empty_page_has_required_fields(client, unique_id: str) -> None:
    flow_id = f"a2a_empty_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        page = await post_rpc(client, flow_id, LIST_TASKS, {"contextId": f"ctx-{unique_id}"})
        assert page["result"] == {"tasks": [], "nextPageToken": "", "pageSize": 50, "totalSize": 0}
    finally:
        await delete_flow(client, flow_id)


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
async def test_stream_error_is_one_rpc_frame(client, unique_id, method, params, code):
    flow_id = f"a2a_error_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        response = await client.post(
            rpc_url(flow_id),
            headers=a2a_headers({"Accept": "text/event-stream"}),
            json=a2a_rpc(method, params, rpc_id=42),
        )
        assert "text/event-stream" in response.headers["content-type"], response.text
        (frame,) = parse_sse_results(response.text)
        assert frame["id"] == 42
        assert frame["error"]["code"] == code
    finally:
        await delete_flow(client, flow_id)
