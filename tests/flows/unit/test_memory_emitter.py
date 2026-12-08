"""События памяти в A2A-стриме: recall/retain артефакты BaseEmitter и дедупликация recall-хука.

InMemoryEmitter — реальный BaseEmitter: проверяем точную форму артефактов, которую
парсит flow-ui во всех вариантах чата, и дедупликацию событий recall в агентном цикле.
"""

from __future__ import annotations

import pytest
from a2a.types import TaskArtifactUpdateEvent

from apps.flows.src.runtime.llm_context_memory import CRMContextMemorySource, MemoryRecallHook
from apps.flows.src.state import ExecutionState
from apps.flows.src.streaming import InMemoryEmitter
from core.a2a.codec import get_part_data

pytestmark = [pytest.mark.no_test_doubles]


def _state(unique_id: str) -> ExecutionState:
    return ExecutionState(
        task_id=f"task-{unique_id}",
        context_id=f"ctx-{unique_id}",
        user_id="u1",
        session_id=f"memory:{unique_id}",
    )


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
        emitter = InMemoryEmitter(state=_state(unique_id))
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
        emitter = InMemoryEmitter(state=_state(unique_id))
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
        emitter = InMemoryEmitter(state=_state(unique_id))
        with pytest.raises(ValueError):
            await emitter.emit_memory_recall(
                namespace="  ", namespaces=["agent-memory"], query_preview="q", hit_count=0, channels={}, top=[], duration_ms=1,
            )
        with pytest.raises(ValueError):
            await emitter.emit_memory_retain(namespace="", written_count=1, types={})


class _RecallClient:
    """Минимальный клиент контура памяти для юнит-проверки источника."""

    def __init__(self, items: list[dict[str, object]]) -> None:
        self._items = items
        self.calls: list[dict[str, object]] = []

    async def recall_memory(self, request: dict[str, object]) -> dict[str, object]:
        self.calls.append(request)
        return {"items": list(self._items)}


def _source(client: _RecallClient, on_recall: MemoryRecallHook | None) -> CRMContextMemorySource:
    return CRMContextMemorySource(
        crm_client=client,  # type: ignore[arg-type]
        namespace="agent-memory",
        session_id="s1",
        recall_budget="medium",
        max_tokens=1000,
        include_sources=False,
        freshness_days=None,
        on_recall=on_recall,
    )


class _Request:
    def __init__(self, query: str) -> None:
        self.query = query


class TestRecallHook:
    async def test_hook_receives_full_payload(self, unique_id: str) -> None:
        client = _RecallClient([
            {"name": "Факт А", "entity_type": "fact", "score": 0.9, "match_types": ["text", "semantic"], "content": "Текст факта А"},
            {"name": "Факт Б", "entity_type": "fact", "score": 0.5, "match_types": ["semantic"], "content": "Текст факта Б"},
        ])
        events: list[dict[str, object]] = []

        async def on_recall(**kwargs: object) -> None:
            events.append(kwargs)

        source = _source(client, on_recall)
        blocks = await source.collect(_Request("что мы решили?"))  # type: ignore[arg-type]
        assert len(blocks) == 1
        assert len(events) == 1
        event = events[0]
        assert event["namespace"] == "agent-memory"
        assert event["hit_count"] == 2
        assert event["channels"] == {"text": 1, "semantic": 2}
        assert event["query_preview"] == "что мы решили?"
        assert len(event["top"]) == 2
        assert isinstance(event["duration_ms"], int)

    async def test_same_query_emits_once_per_run(self, unique_id: str) -> None:
        """Агентный цикл пересобирает контекст на каждой итерации с тем же запросом —
        пользователь видит один чип recall, а не стопку дублей."""
        client = _RecallClient([])
        events: list[dict[str, object]] = []

        async def on_recall(**kwargs: object) -> None:
            events.append(kwargs)

        source = _source(client, on_recall)
        for _ in range(3):
            await source.collect(_Request("тот же вопрос"))  # type: ignore[arg-type]
        assert len(client.calls) == 3  # recall реально выполняется каждый раз
        assert len(events) == 1  # но событие для пользователя — одно

    async def test_distinct_queries_emit_each(self, unique_id: str) -> None:
        client = _RecallClient([])
        events: list[dict[str, object]] = []

        async def on_recall(**kwargs: object) -> None:
            events.append(kwargs)

        source = _source(client, on_recall)
        await source.collect(_Request("первый"))  # type: ignore[arg-type]
        await source.collect(_Request("второй"))  # type: ignore[arg-type]
        assert len(events) == 2

    async def test_no_hook_no_crash(self, unique_id: str) -> None:
        client = _RecallClient([])
        source = _source(client, None)
        await source.collect(_Request("вопрос"))  # type: ignore[arg-type]
        assert len(client.calls) == 1
