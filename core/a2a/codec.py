"""Codec для A2A protobuf Message/Part/Struct ↔ JSON dict."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import cast

from a2a.types import (
    Artifact,
    ListTaskPushNotificationConfigsResponse,
    ListTasksResponse,
    Message,
    Part,
    StreamResponse,
    Task,
    TaskArtifactUpdateEvent,
    TaskStatusUpdateEvent,
)
from google.protobuf.json_format import MessageToDict, Parse, ParseDict
from google.protobuf.message import Message as ProtoMessage
from google.protobuf.struct_pb2 import Struct, Value

from core.types import JsonObject, JsonValue, require_json_object, require_json_value

_STREAM_RESPONSE_WIRE_KEYS = ("task", "message", "statusUpdate", "artifactUpdate")

_PART_CONTENT_ONEOF = "content"

def message_to_json_dict(message: Message) -> JsonObject:
    """Сериализует protobuf `Message` в ProtoJSON dict (camelCase)."""
    raw = require_json_object(MessageToDict(message), "Message")
    return require_json_object(_restore_json_integers(raw), "Message")


def message_from_json_dict(payload: Mapping[str, JsonValue]) -> Message:
    message = Message()
    _ = ParseDict(dict(payload), message)
    return message


def artifact_to_json_dict(artifact: Artifact) -> JsonObject:
    return require_json_object(MessageToDict(artifact), "Artifact")


def artifact_from_json_dict(payload: Mapping[str, JsonValue]) -> Artifact:
    artifact = Artifact()
    _ = ParseDict(dict(payload), artifact)
    return artifact


def task_to_json_dict(task: Task) -> JsonObject:
    return require_json_object(MessageToDict(task), "Task")


def task_from_json_dict(payload: Mapping[str, JsonValue]) -> Task:
    task = Task()
    _ = ParseDict(dict(payload), task)
    return task


def artifact_update_to_json_dict(event: TaskArtifactUpdateEvent) -> JsonObject:
    return require_json_object(MessageToDict(event), "TaskArtifactUpdateEvent")


def artifact_update_from_json_dict(
    payload: Mapping[str, JsonValue],
) -> TaskArtifactUpdateEvent:
    event = TaskArtifactUpdateEvent()
    _ = ParseDict(dict(payload), event)
    return event


def status_update_to_json_dict(event: TaskStatusUpdateEvent) -> JsonObject:
    return require_json_object(MessageToDict(event), "TaskStatusUpdateEvent")


def status_update_from_json_dict(
    payload: Mapping[str, JsonValue],
) -> TaskStatusUpdateEvent:
    event = TaskStatusUpdateEvent()
    _ = ParseDict(dict(payload), event)
    return event


def struct_from_mapping(mapping: Mapping[str, JsonValue]) -> Struct:
    """Собирает `google.protobuf.Struct` из JSON object."""
    struct = Struct()
    _ = ParseDict(dict(mapping), struct)
    return struct


def _restore_json_integers(value: JsonValue) -> JsonValue:
    """protobuf Struct/Value хранит числа как double; MessageToDict отдаёт float.

    JSON integer (и tool args с schema integer) после round-trip должны снова
    быть int, иначе sandbox/f-string получают 30.0 вместо 30. Safe в пределах
    IEEE-754 exact integer range (±2^53).
    """
    if isinstance(value, float) and value.is_integer() and abs(value) <= 2**53:
        return int(value)
    if isinstance(value, list):
        return [_restore_json_integers(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _restore_json_integers(item)
            for key, item in value.items()
        }
    return value


def mapping_from_struct(struct: Struct) -> JsonObject:
    """Разворачивает `Struct` в JSON object."""
    raw = require_json_object(MessageToDict(struct), "Struct")
    restored = _restore_json_integers(raw)
    return require_json_object(restored, "Struct")


def value_from_json(value: JsonValue) -> Value:
    """Оборачивает JSON value в `google.protobuf.Value`."""
    proto_value = Value()
    _ = Parse(json.dumps(value), proto_value)
    return proto_value


def json_from_value(value: Value) -> JsonValue:
    """Разворачивает `google.protobuf.Value` в JSON value."""
    raw = require_json_value(MessageToDict(value), "Value")
    return _restore_json_integers(raw)

def _part_content_kind(part: Part) -> str | None:
    kind = cast(str | None, part.WhichOneof(_PART_CONTENT_ONEOF))
    return kind


def part_has_text(part: Part) -> bool:
    return _part_content_kind(part) == "text"


def part_has_raw(part: Part) -> bool:
    return _part_content_kind(part) == "raw"


def part_has_url(part: Part) -> bool:
    return _part_content_kind(part) == "url"


def part_has_data(part: Part) -> bool:
    return _part_content_kind(part) == "data"


def get_part_text(part: Part) -> str:
    if not part_has_text(part):
        raise ValueError(f"Part has no text content: {_part_content_kind(part)!r}")
    return part.text


def get_part_raw(part: Part) -> bytes:
    if not part_has_raw(part):
        raise ValueError(f"Part has no raw content: {_part_content_kind(part)!r}")
    return part.raw


def get_part_url(part: Part) -> str:
    if not part_has_url(part):
        raise ValueError(f"Part has no url content: {_part_content_kind(part)!r}")
    return part.url


def get_part_data(part: Part) -> JsonValue:
    if not part_has_data(part):
        raise ValueError(f"Part has no data content: {_part_content_kind(part)!r}")
    return json_from_value(part.data)


def messages_from_json_list(items: Sequence[JsonValue | Message]) -> list[Message]:
    """Нормализует list[Message|dict] в list[Message] (для Pydantic validators)."""
    result: list[Message] = []
    for item in items:
        if isinstance(item, Message):
            result.append(item)
        elif isinstance(item, dict):
            result.append(message_from_json_dict(item))
        else:
            raise ValueError(f"Expected Message or dict, got {type(item)}")
    return result


def messages_to_json_list(messages: Sequence[Message]) -> list[JsonObject]:
    return [message_to_json_dict(message) for message in messages]


def stream_response_from_event(
    event: Task | Message | TaskStatusUpdateEvent | TaskArtifactUpdateEvent,
) -> StreamResponse:
    """Wrap one A2A stream payload into the standard StreamResponse oneof."""
    if isinstance(event, TaskStatusUpdateEvent):
        return StreamResponse(status_update=event)
    if isinstance(event, TaskArtifactUpdateEvent):
        return StreamResponse(artifact_update=event)
    if isinstance(event, Task):
        return StreamResponse(task=event)
    return StreamResponse(message=event)


def stream_response_to_json_dict(stream: StreamResponse) -> JsonObject:
    """Serialize StreamResponse to ProtoJSON; payload oneof is required."""
    if not (
        stream.HasField("task")
        or stream.HasField("message")
        or stream.HasField("status_update")
        or stream.HasField("artifact_update")
    ):
        raise ValueError("StreamResponse payload oneof is required")
    return require_json_object(MessageToDict(stream), "StreamResponse")


def stream_response_from_json_dict(payload: Mapping[str, JsonValue]) -> StreamResponse:
    """Parse ProtoJSON StreamResponse; exactly one payload field must be present."""
    present = [key for key in _STREAM_RESPONSE_WIRE_KEYS if key in payload]
    if len(present) != 1:
        raise ValueError(
            f"StreamResponse requires exactly one of {_STREAM_RESPONSE_WIRE_KEYS}, got {present!r}"
        )
    stream = StreamResponse()
    _ = ParseDict(dict(payload), stream)
    if not (
        stream.HasField("task")
        or stream.HasField("message")
        or stream.HasField("status_update")
        or stream.HasField("artifact_update")
    ):
        raise ValueError("StreamResponse payload oneof is required after parse")
    return stream


def rpc_result_to_json_dict(message: ProtoMessage) -> JsonObject:
    """Serialize one A2A RPC result message to ProtoJSON.

    ProtoJSON опускает required-поля с пустым значением (repeated, string):
    восстанавливает `tasks`/`configs` и `nextPageToken` для list-ответов.
    """
    payload = require_json_object(MessageToDict(message), "a2a.rpc.result")
    if isinstance(message, (ListTasksResponse, ListTaskPushNotificationConfigsResponse)):
        repeated = "tasks" if isinstance(message, ListTasksResponse) else "configs"
        _ = payload.setdefault(repeated, [])
        _ = payload.setdefault("nextPageToken", "")
        if isinstance(message, ListTasksResponse):
            _ = payload.setdefault("pageSize", message.page_size)
            _ = payload.setdefault("totalSize", message.total_size)
    return payload


__all__ = [
    "artifact_from_json_dict",
    "artifact_to_json_dict",
    "artifact_update_from_json_dict",
    "artifact_update_to_json_dict",
    "message_to_json_dict",
    "message_from_json_dict",
    "struct_from_mapping",
    "mapping_from_struct",
    "value_from_json",
    "json_from_value",
    "part_has_text",
    "part_has_raw",
    "part_has_url",
    "part_has_data",
    "get_part_text",
    "get_part_raw",
    "get_part_url",
    "get_part_data",
    "messages_from_json_list",
    "messages_to_json_list",
    "rpc_result_to_json_dict",
    "status_update_from_json_dict",
    "status_update_to_json_dict",
    "stream_response_from_event",
    "stream_response_from_json_dict",
    "stream_response_to_json_dict",
    "task_from_json_dict",
    "task_to_json_dict",
]
