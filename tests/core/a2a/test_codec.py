"""Unit: A2A Message codec — ProtoJSON 1.0."""

from __future__ import annotations

import pytest
from a2a.helpers.proto_helpers import new_data_part, new_text_part
from a2a.types import (
    Artifact,
    ListTaskPushNotificationConfigsResponse,
    ListTasksResponse,
    Message,
    Part,
    Role,
    StreamResponse,
    Task,
    TaskState,
    TaskStatus,
)
from a2a.types.a2a_pb2 import ROLE_USER
from google.protobuf.json_format import ParseError

from core.a2a.codec import (
    artifact_from_json_dict,
    artifact_to_json_dict,
    get_part_text,
    message_from_json_dict,
    message_to_json_dict,
    messages_from_json_list,
    rpc_result_to_json_dict,
    stream_response_from_event,
    stream_response_from_json_dict,
    stream_response_to_json_dict,
    task_from_json_dict,
    task_to_json_dict,
)


def test_message_from_protojson_roundtrip() -> None:
    payload = {
        "messageId": "m1",
        "role": "ROLE_USER",
        "parts": [{"text": "hello"}],
        "contextId": "ctx",
        "taskId": "tid",
    }
    message = message_from_json_dict(payload)
    assert message.role == ROLE_USER
    assert get_part_text(message.parts[0]) == "hello"
    dumped = message_to_json_dict(message)
    assert dumped["messageId"] == "m1"
    assert dumped["role"] == "ROLE_USER"
    assert "kind" not in dumped


@pytest.mark.parametrize("role", ["user", "assistant", "system", "AGENT"])
def test_message_requires_protojson_role(role: str) -> None:
    with pytest.raises(ParseError):
        messages_from_json_list([{"role": role, "parts": [{"text": "reply"}]}])


def test_message_and_task_reject_unknown_discriminators() -> None:
    with pytest.raises(ParseError):
        message_from_json_dict({"kind": "message", "role": "ROLE_USER"})
    with pytest.raises(ParseError):
        task_from_json_dict({"history": [{"role": "ROLE_AGENT", "parts": [{"kind": "text", "text": "x"}]}]})


def test_artifact_rejects_unknown_part_fields() -> None:
    with pytest.raises(ParseError):
        artifact_from_json_dict({"parts": [{"kind": "text", "text": "x"}]})


def test_data_null_is_a_present_part_in_task_snapshot() -> None:
    payload = {"artifacts": [{"artifactId": "answer", "parts": [{"data": None}]}]}
    assert task_to_json_dict(task_from_json_dict(payload)) == payload


def test_message_from_json_rejects_unknown_proto_fields() -> None:
    with pytest.raises(ParseError):
        _ = message_from_json_dict(
            {
                "messageId": "m3",
                "role": "ROLE_USER",
                "parts": [{"text": "x"}],
                "notAField": True,
            }
        )


def test_artifact_codec_round_trips_mixed_parts_metadata_and_extensions() -> None:
    artifact = Artifact(
        artifact_id="artifact-1",
        name="custom",
        description="mixed",
        parts=[
            new_text_part("text"),
            Part(raw=b"raw", filename="raw.bin", media_type="application/octet-stream"),
            Part(url="https://files.linnex.io/download/1"),
            new_data_part({"nested": {"value": True}}),
        ],
        extensions=["https://linnex.io/a2a/extensions/example/v1"],
    )

    dumped = artifact_to_json_dict(artifact)
    restored = artifact_from_json_dict(dumped)

    assert artifact_to_json_dict(restored) == dumped


def test_task_codec_round_trips_complete_lossless_snapshot() -> None:
    task = Task(
        id="task-1",
        context_id="context-1",
        status=TaskStatus(
            state=TaskState.TASK_STATE_COMPLETED,
            message=Message(
                message_id="agent-1",
                role=Role.ROLE_AGENT,
                parts=[new_text_part("done")],
            ),
        ),
        artifacts=[
            Artifact(
                artifact_id="artifact-1",
                name="custom",
                parts=[new_data_part({"value": 1})],
            )
        ],
        history=[
            Message(
                message_id="user-1",
                role=Role.ROLE_USER,
                parts=[new_text_part("start")],
            )
        ],
    )

    dumped = task_to_json_dict(task)
    restored = task_from_json_dict(dumped)

    assert task_to_json_dict(restored) == dumped


def test_stream_response_codec_requires_exactly_one_payload() -> None:
    task = Task(
        id="task-1",
        context_id="context-1",
        status=TaskStatus(state=TaskState.TASK_STATE_WORKING),
    )
    stream = stream_response_from_event(task)
    dumped = stream_response_to_json_dict(stream)
    assert "task" in dumped
    restored = stream_response_from_json_dict(dumped)
    assert restored.HasField("task")
    assert restored.task.id == "task-1"

    with pytest.raises(ValueError, match="exactly one"):
        _ = stream_response_from_json_dict({})

    empty = StreamResponse()
    with pytest.raises(ValueError, match="payload oneof is required"):
        _ = stream_response_to_json_dict(empty)


def test_rpc_result_restores_required_empty_list_fields() -> None:
    """ProtoJSON опускает пустые repeated/string; wire-контракт требует их присутствия.

    flow-ui клиент падает с "ListTasks result.tasks must be an array", когда
    `tasks` отсутствует в ответе на пустой контекст.
    """
    dumped = rpc_result_to_json_dict(ListTasksResponse())
    assert dumped == {"tasks": [], "nextPageToken": "", "pageSize": 0, "totalSize": 0}

    cfg_dumped = rpc_result_to_json_dict(ListTaskPushNotificationConfigsResponse())
    assert cfg_dumped == {"configs": [], "nextPageToken": ""}


def test_rpc_result_preserves_nonempty_list_fields() -> None:
    task = Task(
        id="task-1",
        context_id="context-1",
        status=TaskStatus(state=TaskState.TASK_STATE_WORKING),
    )
    dumped = rpc_result_to_json_dict(
        ListTasksResponse(tasks=[task], next_page_token="7", page_size=50, total_size=1)
    )
    assert len(dumped["tasks"]) == 1
    assert dumped["tasks"][0]["id"] == "task-1"
    assert dumped["nextPageToken"] == "7"


def test_rpc_result_leaves_other_messages_untouched() -> None:
    message = Message(
        message_id="m1",
        role=Role.ROLE_USER,
        parts=[new_text_part("hi")],
    )
    dumped = rpc_result_to_json_dict(message)
    assert "tasks" not in dumped
    assert "nextPageToken" not in dumped
    assert dumped["messageId"] == "m1"
