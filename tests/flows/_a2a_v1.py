"""Shared A2A Protocol 1.0 helpers for flows tests (hard cut, no 0.3 aliases)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from httpx2 import AsyncClient

from core.a2a.methods import (
    CANCEL_TASK,
    CREATE_TASK_PUSH_NOTIFICATION_CONFIG,
    DELETE_TASK_PUSH_NOTIFICATION_CONFIG,
    GET_TASK,
    GET_TASK_PUSH_NOTIFICATION_CONFIG,
    LIST_TASK_PUSH_NOTIFICATION_CONFIGS,
    SEND_MESSAGE,
    SEND_STREAMING_MESSAGE,
    SUBSCRIBE_TO_TASK,
)

A2A_VERSION_HEADER = "A2A-Version"
A2A_PROTOCOL_VERSION = "1.0"

A2A_HEADERS: dict[str, str] = {A2A_VERSION_HEADER: A2A_PROTOCOL_VERSION}

WIRE_TASK_STATES: frozenset[str] = frozenset(
    {
        "TASK_STATE_SUBMITTED",
        "TASK_STATE_WORKING",
        "TASK_STATE_COMPLETED",
        "TASK_STATE_FAILED",
        "TASK_STATE_CANCELED",
        "TASK_STATE_INPUT_REQUIRED",
        "TASK_STATE_REJECTED",
        "TASK_STATE_AUTH_REQUIRED",
    }
)
A2A_OPEN_STATES = frozenset({"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"})
A2A_GET_TASK_POLL_SECONDS = 60.0
A2A_GET_TASK_POLL_INTERVAL_SECONDS = 0.3


def a2a_headers(base: dict[str, str] | None = None) -> dict[str, str]:
    """Merges A2A-Version: 1.0 into request headers."""
    merged = dict(base or {})
    merged[A2A_VERSION_HEADER] = A2A_PROTOCOL_VERSION
    return merged


def a2a_text_message(
    text: str,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
) -> dict[str, Any]:
    """ProtoJSON Message: ROLE_USER + Part{text}."""
    message: dict[str, Any] = {
        "messageId": str(uuid.uuid4()),
        "role": "ROLE_USER",
        "parts": [{"text": text}],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
    return message


def a2a_rpc(
    method: str,
    params: dict[str, Any],
    *,
    rpc_id: str | int | None = None,
) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()) if rpc_id is None else rpc_id,
        "method": method,
        "params": params,
    }


def a2a_task(data: dict[str, Any]) -> dict[str, Any]:
    assert "error" not in data, data.get("error")
    task = data.get("result")
    assert isinstance(task, dict), data
    return task


def a2a_task_state(task: dict[str, Any]) -> str:
    status = task.get("status")
    assert isinstance(status, dict), task
    state = status.get("state")
    assert isinstance(state, str) and state, task
    return state


async def a2a_send_and_wait(
    client: AsyncClient, headers: dict[str, str], *, flow_id: str, context_id: str, text: str,
    attachment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Enqueue the message without holding an HTTP worker for the graph."""
    message = a2a_text_message(text, context_id=context_id)
    if attachment is not None:
        message["parts"].append(attachment)
    response = await client.post(
        f"/flows/api/v1/{flow_id}",
        headers=headers,
        json=a2a_rpc(SEND_MESSAGE, {"message": message, "configuration": {"returnImmediately": True}}),
    )
    assert response.status_code == 200, response.text
    return await a2a_wait_task_completed(client, headers, flow_id=flow_id, data=response.json())


async def a2a_wait_task_completed(
    client: Any,
    headers: dict[str, str],
    *,
    flow_id: str,
    data: dict[str, Any],
    poll_seconds: float = A2A_GET_TASK_POLL_SECONDS,
    poll_interval_seconds: float = A2A_GET_TASK_POLL_INTERVAL_SECONDS,
) -> dict[str, Any]:
    """Poll GetTask after returnImmediately SendMessage until COMPLETED."""
    task = a2a_task(data)["task"]
    if a2a_task_state(task) not in A2A_OPEN_STATES:
        assert a2a_task_state(task) == "TASK_STATE_COMPLETED", data
        return task
    task_id = task.get("id")
    assert isinstance(task_id, str) and task_id, data
    return await a2a_wait_task_by_id(
        client, headers, flow_id=flow_id, task_id=task_id,
        poll_seconds=poll_seconds, poll_interval_seconds=poll_interval_seconds,
    )


async def a2a_wait_task_by_id(
    client: Any,
    headers: dict[str, str],
    *,
    flow_id: str,
    task_id: str,
    history_length: int | None = None,
    poll_seconds: float = A2A_GET_TASK_POLL_SECONDS,
    poll_interval_seconds: float = A2A_GET_TASK_POLL_INTERVAL_SECONDS,
) -> dict[str, Any]:
    params: dict[str, Any] = {"id": task_id}
    if history_length is not None:
        params["historyLength"] = history_length
    deadline = time.monotonic() + poll_seconds
    last = None
    while time.monotonic() < deadline:
        poll = await client.post(
            f"/flows/api/v1/{flow_id}",
            headers=headers,
            json=a2a_rpc(GET_TASK, params),
        )
        assert poll.status_code == 200, poll.text
        last = poll.json()
        polled = a2a_task(last)
        assert polled["id"] == task_id, last
        if a2a_task_state(polled) not in A2A_OPEN_STATES:
            assert a2a_task_state(polled) == "TASK_STATE_COMPLETED", last
            return polled
        await asyncio.sleep(poll_interval_seconds)
    raise AssertionError(
        f"A2A task {task_id} did not complete within {poll_seconds}s: {last}"
    )


def a2a_send_message(
    text: str,
    *,
    context_id: str | None = None,
    task_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    rpc_id: str | int | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "message": a2a_text_message(text, context_id=context_id, task_id=task_id)
    }
    if metadata is not None:
        params["metadata"] = metadata
    return a2a_rpc(SEND_MESSAGE, params, rpc_id=rpc_id)


def a2a_send_streaming_message(
    text: str,
    *,
    context_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    rpc_id: str | int | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"message": a2a_text_message(text, context_id=context_id)}
    if metadata is not None:
        params["metadata"] = metadata
    return a2a_rpc(SEND_STREAMING_MESSAGE, params, rpc_id=rpc_id)


__all__ = [
    "A2A_GET_TASK_POLL_INTERVAL_SECONDS",
    "A2A_GET_TASK_POLL_SECONDS",
    "A2A_HEADERS",
    "A2A_OPEN_STATES",
    "A2A_PROTOCOL_VERSION",
    "A2A_VERSION_HEADER",
    "CANCEL_TASK",
    "CREATE_TASK_PUSH_NOTIFICATION_CONFIG",
    "DELETE_TASK_PUSH_NOTIFICATION_CONFIG",
    "GET_TASK",
    "GET_TASK_PUSH_NOTIFICATION_CONFIG",
    "LIST_TASK_PUSH_NOTIFICATION_CONFIGS",
    "SEND_MESSAGE",
    "SEND_STREAMING_MESSAGE",
    "SUBSCRIBE_TO_TASK",
    "WIRE_TASK_STATES",
    "a2a_headers",
    "a2a_rpc",
    "a2a_send_message",
    "a2a_send_streaming_message",
    "a2a_task",
    "a2a_task_state",
    "a2a_text_message",
    "a2a_wait_task_by_id",
    "a2a_wait_task_completed",
]


def parse_sse(text: str) -> list[dict[str, Any]]:
    """Read JSON-RPC data frames, rejecting malformed payloads."""
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            continue
        frame = json.loads(payload)
        assert isinstance(frame, dict), "SSE data frame must be an object"
        events.append(frame)
    return events


def validate_jsonrpc_response(data: dict[str, Any]) -> None:
    """Строгая валидация JSON-RPC 2.0 response."""
    assert "jsonrpc" in data, "JSON-RPC response MUST have 'jsonrpc' field"
    assert data["jsonrpc"] == "2.0", "jsonrpc MUST be '2.0'"
    assert "id" in data, "JSON-RPC response MUST have 'id' field"
    assert "result" in data or "error" in data, "JSON-RPC response MUST have 'result' or 'error'"
    if "error" in data:
        assert "code" in data["error"], "JSON-RPC error MUST have 'code'"
        assert "message" in data["error"], "JSON-RPC error MUST have 'message'"
