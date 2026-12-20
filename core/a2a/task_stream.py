"""Shared Redis transport contract for A2A task updates."""

from core.a2a.codec import stream_response_from_json_dict
from core.a2a.task_projection import TaskProjectionEvent
from core.types import parse_json_object


def task_stream_channel(task_id: str) -> str:
    return f"stream:{task_id}"


def parse_event(data: str) -> TaskProjectionEvent:
    """Only incremental StreamResponse updates belong on the task channel."""
    stream = stream_response_from_json_dict(parse_json_object(data, "StreamEvent"))
    if stream.HasField("status_update"):
        return stream.status_update
    if stream.HasField("artifact_update"):
        return stream.artifact_update
    raise ValueError("A2A task stream requires statusUpdate or artifactUpdate")
