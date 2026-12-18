"""SendStreamingMessage SSE StreamResponse shape."""

from __future__ import annotations

import pytest

from core.types import require_json_object
from tests.flows.a2a_conformance.helpers.flows import create_echo_flow, delete_flow
from tests.flows.a2a_conformance.helpers.rpc import send_streaming, stream_terminal_state

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(90, func_only=True),
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
]


async def test_send_streaming_message_frames_are_stream_response(
    client, unique_id: str
) -> None:
    flow_id = f"a2a_conf_stream_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        frames = await send_streaming(
            client,
            flow_id,
            f"stream-{unique_id}",
            context_id=f"ctx-stream-{unique_id}",
        )
        assert len(frames) >= 2
        first = require_json_object(frames[0]["result"], "first frame")
        assert set(first) == {"task"}
        task = require_json_object(first["task"], "submitted task")
        assert require_json_object(task["status"])["state"] == "TASK_STATE_SUBMITTED"
        assert task["contextId"] == f"ctx-stream-{unique_id}"
        assert isinstance(task["id"], str) and task["id"]
        for frame in frames[1:]:
            assert "error" not in frame, frame
            assert frame["id"] == frames[0]["id"]
            result = require_json_object(frame["result"], "update")
            assert len(result) == 1
            kind, update = next(iter(result.items()))
            assert kind in {"statusUpdate", "artifactUpdate"}
            event = require_json_object(update, kind)
            assert event["taskId"] == task["id"] and event["contextId"] == task["contextId"]
        assert stream_terminal_state(frames) == "TASK_STATE_COMPLETED"
    finally:
        await delete_flow(client, flow_id)
