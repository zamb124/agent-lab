"""События памяти в A2A-стриме: recall/retain артефакты BaseEmitter.

InMemoryEmitter — реальный BaseEmitter: проверяем точную форму артефактов, которую
парсит flow-ui во всех вариантах чата,.
"""

from __future__ import annotations

import pytest
from a2a.types import TaskArtifactUpdateEvent

from apps.flows.src.streaming import InMemoryEmitter
from core.a2a.codec import get_part_data
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.no_test_doubles]


def _memory_events(emitter: InMemoryEmitter) -> list[TaskArtifactUpdateEvent]:
    return [
        event
        for event in emitter.events
        if isinstance(event, TaskArtifactUpdateEvent)
        and isinstance(event.artifact.name, str)
        and event.artifact.name.startswith("memory:")
    ]


class TestEmitMemoryArtifacts:
    async def test_recall_artifact_shape(self, unique_id: str) -> None:
        emitter = InMemoryEmitter(
            state=workflow_state(flow_id="memory", unique_id=unique_id, user_id="u1")
        )
        await emitter.emit_memory_recall(
            namespace="agent-memory",
            namespaces=["agent-memory", "client-memory"],
            query_preview="что решили по закупке",
            hit_count=2,
            channels={"text": 1, "semantic": 1},
            top=[{"name": "Решение по закупке", "entity_type": "fact", "score": 0.9}],
            duration_ms=42,
        )
        (event,) = _memory_events(emitter)
        assert event.artifact.name.startswith("memory:recall:")
        assert event.last_chunk is True and event.append is False
        payload = get_part_data(event.artifact.parts[0])
        assert payload["kind"] == "recall"
        assert payload["namespace"] == "agent-memory"
        assert payload["namespaces"] == ["agent-memory", "client-memory"]
        assert payload["hit_count"] == 2
        assert payload["channels"] == {"text": 1, "semantic": 1}
        assert payload["top"][0]["name"] == "Решение по закупке"
        assert payload["duration_ms"] == 42

    async def test_retain_artifact_shape(self, unique_id: str) -> None:
        emitter = InMemoryEmitter(
            state=workflow_state(flow_id="memory", unique_id=unique_id, user_id="u1")
        )
        await emitter.emit_memory_retain(
            namespace="agent-memory",
            written_count=2,
            types={"note": 1, "fact": 1},
        )
        (event,) = _memory_events(emitter)
        assert event.artifact.name.startswith("memory:retain:")
        payload = get_part_data(event.artifact.parts[0])
        assert payload["kind"] == "retain"
        assert payload["written_count"] == 2
        assert payload["types"] == {"note": 1, "fact": 1}

    async def test_empty_namespace_rejected(self, unique_id: str) -> None:
        emitter = InMemoryEmitter(
            state=workflow_state(flow_id="memory", unique_id=unique_id, user_id="u1")
        )
        with pytest.raises(ValueError):
            await emitter.emit_memory_recall(
                namespace="  ", namespaces=["agent-memory"], query_preview="q", hit_count=0, channels={}, top=[], duration_ms=1,
            )
        with pytest.raises(ValueError):
            await emitter.emit_memory_retain(namespace="", written_count=1, types={})
