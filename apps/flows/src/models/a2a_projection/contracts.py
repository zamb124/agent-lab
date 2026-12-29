"""Строки проекции A2A Task в базе flows."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import LiteralString

from a2a.types import (
    Message,
    Task,
    TaskState,
)
from oxyde import execute_raw

from core.a2a.task_projection import TaskProjectionEvent
from core.models.platform_model import PlatformModel
from core.types import require_json_object
from core.utils.time import Instant

A2A_TASK_SNAPSHOT_KIND = "task"
ARTIFACT_UPDATE_KIND = "artifact_update"
STATUS_UPDATE_KIND = "status_update"


class A2ATaskRepositoryError(RuntimeError):
    """A durable A2A projection invariant was violated."""


class A2ATaskProjectionMismatchError(A2ATaskRepositoryError):
    """The query projection differs from a replay of the task event ledger."""


@dataclass(frozen=True)
class A2AEventAppendResult:
    event: TaskProjectionEvent
    sequence: int
    event_identity: str
    was_created: bool


@dataclass(frozen=True)
class A2AStoredEvent:
    sequence: int
    event_identity: str
    event: TaskProjectionEvent
    source_fingerprint: str
    published_at: Instant | None


def fingerprint_proto(message: Message | Task | TaskProjectionEvent) -> str:
    return hashlib.sha256(message.SerializeToString(deterministic=True)).hexdigest()


def task_state_name(task: Task) -> str:
    if not task.HasField("status"):
        raise A2ATaskRepositoryError(f"Task {task.id!r} must contain status")
    return TaskState.Name(task.status.state)


async def read_projection_rows[T: PlatformModel](
    model: type[T], query: LiteralString, params: list[str | int],
) -> list[T]:
    """Decode row_to_json(row)::text once, preserving binary64 protobuf values.

    A JSONB round trip through the driver's number decoder can change a score
    by one ULP. Even that change invalidates a deterministic protobuf digest.
    """
    rows = await execute_raw(query, params, using="flows")
    result: list[T] = []
    for row in rows:
        document = require_json_object(row, "A2A row")["document"]
        if not isinstance(document, str):
            raise A2ATaskProjectionMismatchError("Invalid A2A row encoding")
        result.append(model.model_validate_json(document))
    return result
