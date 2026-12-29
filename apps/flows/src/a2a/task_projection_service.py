"""Atomic A2A projection-before-publication application service."""

from __future__ import annotations

import json
from time import perf_counter
from typing import final
from uuid import uuid4

from a2a.types import (
    TaskArtifactUpdateEvent,
    TaskStatusUpdateEvent,
)

from apps.flows.src.models.a2a_projection import A2ATaskEvent, A2ATaskProjection, event_from_row
from core.a2a import mapping_from_struct, stream_response_from_event, struct_from_mapping
from core.a2a.codec import stream_response_to_json_dict
from core.a2a.task_stream import task_stream_channel
from core.clients.redis_client import RedisClient
from core.logging import get_logger
from core.types import JsonObject, require_json_object

logger = get_logger(__name__)

StreamEvent = TaskArtifactUpdateEvent | TaskStatusUpdateEvent


def _event_identity(event: StreamEvent) -> str:
    metadata = mapping_from_struct(event.metadata) if event.HasField("metadata") else {}
    existing = metadata.get("platformEventId")
    if existing is not None:
        if not isinstance(existing, str) or existing.strip() == "":
            raise ValueError("A2A event metadata.platformEventId must be a non-empty string")
        return existing
    identity = str(uuid4())
    metadata["platformEventId"] = identity
    event.metadata.CopyFrom(struct_from_mapping(metadata))
    return identity


@final
class A2ATaskProjectionService:
    """Commits exact events before exposing them through the ephemeral live tail."""

    def __init__(
        self,
        *,
        redis_client: RedisClient,
    ) -> None:
        self._redis: RedisClient = redis_client

    @property
    def redis_client(self) -> RedisClient:
        return self._redis

    async def publish(
        self, *, company_id: str, event: StreamEvent, expected_sequence: int | None = None,
    ) -> StreamEvent:
        """Persist/enrich one event, publish exact stored bytes, acknowledge delivery."""
        identity = _event_identity(event)
        started = perf_counter()
        appended = await A2ATaskProjection.append_event(
            company_id=company_id,
            event=event,
            event_identity=identity,
            expected_sequence=expected_sequence,
        )
        committed = perf_counter()
        published = await self._deliver(company_id, appended.event, identity)
        logger.info(
            "a2a.delivery",
            task_id=appended.event.task_id, sequence=appended.sequence,
            event_bytes=appended.event.ByteSize(), duplicate=not appended.was_created,
            persist_ms=round((committed - started) * 1000, 2),
            publish_ms=round((published - committed) * 1000, 2),
            ack_ms=round((perf_counter() - published) * 1000, 2),
        )
        return appended.event

    async def recover_unpublished(self, *, limit: int = 100) -> int:
        """Republish committed outbox rows after a Redis/process failure."""
        pending = await A2ATaskEvent.reserve_pending_events_by_created_at_asc(limit=limit)
        for item in pending:
            _ = await self._deliver(item.company_id, event_from_row(item), item.event_identity)
        return len(pending)

    async def _deliver(self, company_id: str, event: StreamEvent, identity: str) -> float:
        """Publish the committed payload and acknowledge only successful delivery."""
        stream = stream_response_from_event(event)
        event_dict = stream_response_to_json_dict(stream)
        channel = task_stream_channel(event.task_id)
        event_kind = (
            "artifactUpdate"
            if isinstance(event, TaskArtifactUpdateEvent)
            else "statusUpdate"
        )
        logger.debug(
            "a2a.stream.publish",
            event_kind=event_kind,
            task_id=event.task_id,
            channel=channel,
        )
        payload: JsonObject = require_json_object(event_dict, "A2A StreamResponse")
        _ = await self._redis.publish(
            channel,
            json.dumps(payload, ensure_ascii=False),
        )
        published = perf_counter()
        await A2ATaskEvent.mark_published_by_event_identity(
            company_id=company_id, task_id=event.task_id, event_identity=identity,
        )
        return published


__all__ = ["A2ATaskProjectionService"]
