"""
Тесты streaming: EventEmitter, EventSubscriber и is_final_event.

Проверяет корректную обработку финальных событий и синхронизацию подписки.
"""

import asyncio
import uuid
from typing import cast

import pytest
from a2a.helpers.proto_helpers import new_text_part
from a2a.types import (
    Artifact,
    Message,
    Part,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)
from a2a.types.a2a_pb2 import (
    ROLE_AGENT,
    TASK_STATE_CANCELED,
    TASK_STATE_COMPLETED,
    TASK_STATE_FAILED,
    TASK_STATE_INPUT_REQUIRED,
    TASK_STATE_SUBMITTED,
    TASK_STATE_WORKING,
)

from apps.flows.config import get_settings
from apps.flows.src.a2a import A2ATaskProjectionService
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.streaming import Emitter, EventSubscriber, InMemoryEmitter, StreamEvent
from apps.flows.src.streaming.subscriber import event_platform_sequence, is_final_event
from core.a2a import TERMINAL_A2A_TASK_STATES, mapping_from_struct, struct_from_mapping
from core.a2a.task_stream import parse_event
from core.clients.redis_client import RedisClient
from core.types import JsonObject
from tests.flows.fixtures.state import workflow_state


def _status_event(
    *,
    state: int,
    context_id: str = "ctx",
    task_id: str = "task",
    metadata: JsonObject | None = None,
    message: Message | None = None,
) -> TaskStatusUpdateEvent:
    status = TaskStatus(state=cast(TaskState, state))
    if message is not None:
        status.message.CopyFrom(message)
    event = TaskStatusUpdateEvent(
        context_id=context_id,
        task_id=task_id,
        status=status,
    )
    if metadata:
        event.metadata.CopyFrom(struct_from_mapping(metadata))
    return event


@pytest.mark.parametrize(
    "payload",
    [
        '{"taskId":"t","status":{"state":"TASK_STATE_COMPLETED"}}',
        '{"taskId":"t","artifact":{"artifactId":"a"}}',
        '{"statusUpdate":{"taskId":"t"},"artifactUpdate":{"taskId":"t"}}',
        '{"task":{"id":"t"}}',
    ],
)
def test_redis_requires_one_stream_update(payload: str) -> None:
    with pytest.raises(ValueError):
        parse_event(payload)


class TestIsFinalEvent:
    """Тесты для is_final_event()."""

    def test_completed_is_final(self):
        """TASK_STATE_COMPLETED -> финальное событие."""
        assert is_final_event(_status_event(state=TASK_STATE_COMPLETED)) is True

    def test_failed_is_final(self):
        """TASK_STATE_FAILED -> финальное событие."""
        assert is_final_event(_status_event(state=TASK_STATE_FAILED)) is True

    def test_input_required_is_final(self):
        """TASK_STATE_INPUT_REQUIRED -> финальное событие."""
        assert is_final_event(_status_event(state=TASK_STATE_INPUT_REQUIRED)) is True

    def test_canceled_is_final(self):
        """TASK_STATE_CANCELED -> финальное событие."""
        assert is_final_event(_status_event(state=TASK_STATE_CANCELED)) is True

    def test_working_is_not_final(self):
        """TASK_STATE_WORKING -> НЕ финальное (tool_call / ping)."""
        assert is_final_event(_status_event(state=TASK_STATE_WORKING)) is False

    @pytest.mark.asyncio
    async def test_ping_event_is_working_non_final(self):
        """Heartbeat идет как statusUpdate WORKING и не закрывает stream."""
        state = workflow_state(
            flow_id="test-agent", task_id="task-ping", context_id="ctx-ping", user_id="test-user"
        )
        emitter = InMemoryEmitter(state)

        await emitter.emit_ping(sequence=7)

        assert len(emitter.events) == 1
        event = emitter.events[0]
        assert isinstance(event, TaskStatusUpdateEvent)
        assert event.status.state == TASK_STATE_WORKING
        meta = mapping_from_struct(event.metadata)
        assert meta["platform_ping"] is True
        assert meta["sequence"] == 7
        assert is_final_event(event) is False

    def test_artifact_update_is_not_final(self):
        """TaskArtifactUpdateEvent никогда не финальное."""
        artifact = Artifact(
            artifact_id="test-id",
            parts=[Part(text="test")],
        )
        event = TaskArtifactUpdateEvent(
            context_id="ctx",
            task_id="task",
            artifact=artifact,
            append=True,
            last_chunk=True,
        )
        assert is_final_event(event) is False

    def test_terminal_states_constant(self):
        """Проверяем что все терминальные состояния учтены."""
        assert TASK_STATE_COMPLETED in TERMINAL_A2A_TASK_STATES
        assert TASK_STATE_FAILED in TERMINAL_A2A_TASK_STATES
        assert TASK_STATE_CANCELED in TERMINAL_A2A_TASK_STATES
        assert TASK_STATE_WORKING not in TERMINAL_A2A_TASK_STATES
        assert TASK_STATE_SUBMITTED not in TERMINAL_A2A_TASK_STATES

    def test_agent_handoff_input_required_is_final(self):
        """Ход завершается при передаче управления дочернему агенту."""
        event = _status_event(
            state=TASK_STATE_INPUT_REQUIRED,
            metadata={
                "platform_handoff_continue": True,
                "platform_interrupt": {
                    "body": {"kind": "handoff", "target_flow_id": "child_flow"},
                },
            },
        )
        assert is_final_event(event) is True

    def test_operator_task_input_required_is_final(self):
        """HITL operator_task: подписчик SendStreamingMessage закрывается."""
        event = _status_event(
            state=TASK_STATE_INPUT_REQUIRED,
            metadata={
                "platform_interrupt": {
                    "body": {"kind": "operator_task"},
                },
            },
        )
        assert is_final_event(event) is True

    def test_operator_task_takes_priority_over_handoff_continue(self):
        """Пауза оператора завершает текущий ход даже при platform_handoff_continue."""
        event = _status_event(
            state=TASK_STATE_INPUT_REQUIRED,
            metadata={
                "platform_handoff_continue": True,
                "platform_interrupt": {
                    "body": {"kind": "operator_task"},
                },
            },
        )
        assert is_final_event(event) is True


class TestInMemoryEmitterArtifacts:
    """Stable artifact identity follows a logical emitter stream."""

    @pytest.mark.asyncio
    async def test_text_chunks_share_artifact_id_until_last_chunk(self):
        state = workflow_state(
            flow_id="test-flow",
            task_id="task-stable-artifact",
            context_id="context-stable-artifact",
            user_id="test-user",
        )
        emitter = InMemoryEmitter(state)

        await emitter.emit_text("first", artifact_name="response")
        await emitter.emit_text(
            "second",
            artifact_name="response",
            last_chunk=True,
        )
        await emitter.emit_text(
            "next logical response",
            artifact_name="response",
            last_chunk=True,
        )

        artifact_events = [
            event for event in emitter.events if isinstance(event, TaskArtifactUpdateEvent)
        ]
        assert artifact_events[0].artifact.artifact_id == artifact_events[1].artifact.artifact_id
        assert artifact_events[2].artifact.artifact_id != artifact_events[1].artifact.artifact_id
        assert [event.artifact.name for event in artifact_events] == [
            "response",
            "response",
            "response",
        ]


@pytest.mark.real_taskiq
class TestStreamingWithToolCalls:
    """Интеграционные тесты streaming с tool calls. Реальный Redis."""

    @pytest.fixture
    def redis_client(self) -> RedisClient:
        """Создает Redis клиент для тестов."""
        settings = get_settings()
        return RedisClient(settings.database.redis_url)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("publish_final", [True, False])
    async def test_recover_gap_and_deduplicate_redis(
        self, redis_client: RedisClient, publish_final: bool
    ) -> None:
        company_id = "streaming-test-company"
        task_id = uuid.uuid4().hex
        await redis_client.connect()
        try:
            _ = await A2ATaskProjection.ensure_task(
                company_id=company_id,
                session_id=f"flow:{task_id}",
                flow_id="flow",
                owner_user_id="owner",
                task=Task(
                    id=task_id, context_id=task_id, status=TaskStatus(state=TASK_STATE_SUBMITTED)
                ),
            )
            service = A2ATaskProjectionService(redis_client=redis_client)
            first = _status_event(state=TASK_STATE_WORKING, task_id=task_id, context_id=task_id)
            _ = await service.publish(company_id=company_id, event=first)
            updates = EventSubscriber(redis_client).updates(
                company_id=company_id,
                task_id=task_id,
                after_sequence=0,
                timeout=1.5,
            )
            events = [await anext(updates)]
            _ = await service.publish(company_id=company_id, event=first)
            _ = await A2ATaskProjection.append_event(
                company_id=company_id,
                event_identity=uuid.uuid4().hex,
                event=_status_event(state=TASK_STATE_WORKING, task_id=task_id, context_id=task_id),
            )
            final = _status_event(state=TASK_STATE_COMPLETED, task_id=task_id, context_id=task_id)
            if publish_final:
                _ = await service.publish(company_id=company_id, event=final)
            else:
                _ = await A2ATaskProjection.append_event(
                    company_id=company_id,
                    event_identity=uuid.uuid4().hex,
                    event=final,
                )
            events.extend([event async for event in updates])
            assert [event_platform_sequence(event) for event in events] == [1, 2, 3]
            assert is_final_event(events[-1])
        finally:
            await redis_client.close()

    @pytest.mark.asyncio
    async def test_subscriber_continues_after_working(
        self,
        redis_client: RedisClient,
    ) -> None:
        """
        Подписчик НЕ прекращает подписку при WORKING.

        Сценарий:
        1. LLM решает вызвать tool -> WORKING
        2. Tool выполняется
        3. LLM отвечает -> COMPLETED

        Подписчик должен дождаться COMPLETED, а не прекратить на WORKING.
        """
        await redis_client.connect()

        suffix = uuid.uuid4().hex
        task_id = f"test-tool-call-flow-{suffix}"
        context_id = f"test-context-{suffix}"

        state = workflow_state(
            flow_id="test-agent", task_id=task_id, context_id=context_id, user_id="test-user"
        )
        projection_service = A2ATaskProjectionService(redis_client=redis_client)
        _ = await A2ATaskProjection.ensure_task(
            company_id="streaming-test-company",
            session_id=state.session_id,
            flow_id=state.session_flow_id,
            owner_user_id="streaming-test-user",
            task=Task(
                id=task_id,
                context_id=context_id,
                status=TaskStatus(state=TASK_STATE_SUBMITTED),
            ),
        )
        emitter = Emitter(
            projection_service,
            state,
            company_id="streaming-test-company",
        )
        subscriber = EventSubscriber(redis_client)

        ready_event = asyncio.Event()
        collected_events: list[StreamEvent] = []

        async def collect() -> None:
            async for event in subscriber.subscribe(task_id, timeout=5.0, ready_event=ready_event):
                collected_events.append(event)

        async def emit_sequence() -> None:
            _ = await ready_event.wait()
            await asyncio.sleep(0.05)

            tool_call_msg = Message(
                message_id=str(uuid.uuid4()),
                role=ROLE_AGENT,
                parts=[new_text_part("Calling tool...")],
            )
            tool_call_msg.metadata.CopyFrom(
                struct_from_mapping({"tool_calls": [{"id": "call_1", "name": "calculator"}]})
            )
            await emitter.emit(
                _status_event(
                    state=TASK_STATE_WORKING,
                    context_id=context_id,
                    task_id=task_id,
                    message=tool_call_msg,
                )
            )

            artifact1 = Artifact(
                artifact_id="art1",
                parts=[Part(text="Result: ")],
            )
            await emitter.emit(
                TaskArtifactUpdateEvent(
                    context_id=context_id,
                    task_id=task_id,
                    artifact=artifact1,
                    append=True,
                    last_chunk=False,
                )
            )

            artifact2 = Artifact(
                artifact_id="art2",
                parts=[Part(text="42")],
            )
            await emitter.emit(
                TaskArtifactUpdateEvent(
                    context_id=context_id,
                    task_id=task_id,
                    artifact=artifact2,
                    append=True,
                    last_chunk=True,
                )
            )

            done_msg = Message(
                message_id=str(uuid.uuid4()),
                role=ROLE_AGENT,
                parts=[Part(text="Done")],
            )
            await emitter.emit(
                _status_event(
                    state=TASK_STATE_COMPLETED,
                    context_id=context_id,
                    task_id=task_id,
                    message=done_msg,
                )
            )

        try:
            _ = await asyncio.gather(collect(), emit_sequence())

            assert len(collected_events) == 4

            assert isinstance(collected_events[0], TaskStatusUpdateEvent)
            assert collected_events[0].status.state == TASK_STATE_WORKING

            assert isinstance(collected_events[1], TaskArtifactUpdateEvent)
            assert isinstance(collected_events[2], TaskArtifactUpdateEvent)

            assert isinstance(collected_events[3], TaskStatusUpdateEvent)
            assert collected_events[3].status.state == TASK_STATE_COMPLETED
        finally:
            await redis_client.close()


@pytest.mark.asyncio
async def test_canceled_task_rejects_late_worker_updates(di, unique_id: str) -> None:
    from apps.flows.src.state.cancellation import FlowCancelled

    company_id = f"cancel-{unique_id}"
    task_id = f"task-{unique_id}"
    context_id = f"context-{unique_id}"
    await A2ATaskProjection.ensure_task(
        company_id=company_id,
        session_id=f"flow:{context_id}",
        flow_id="flow",
        owner_user_id="owner",
        task=Task(
            id=task_id, context_id=context_id, status=TaskStatus(state=TASK_STATE_SUBMITTED)
        ),
    )
    service = A2ATaskProjectionService(redis_client=di.redis_client)
    canceled = _status_event(
        state=TASK_STATE_CANCELED, task_id=task_id, context_id=context_id
    )
    await service.publish(company_id=company_id, event=canceled)
    await service.publish(company_id=company_id, event=canceled)
    for state in (TASK_STATE_WORKING, TASK_STATE_INPUT_REQUIRED, TASK_STATE_FAILED, TASK_STATE_COMPLETED):
        with pytest.raises(FlowCancelled):
            await service.publish(
                company_id=company_id,
                event=_status_event(state=state, task_id=task_id, context_id=context_id),
            )
    task, sequence = await A2ATaskProjection.require_any_task_with_sequence(
        company_id=company_id, task_id=task_id
    )
    assert task.status.state == TASK_STATE_CANCELED
    assert sequence == 1


@pytest.mark.asyncio
async def test_batched_response_is_lossless_through_postgres_redis_and_resume(di, unique_id: str) -> None:
    from core.clients.llm.stream_buffer import buffered_stream

    company = f"stream-{unique_id}"
    task_id = str(uuid.uuid4())
    initial = [
        Artifact(artifact_id=str(i), name="context", parts=[Part(text="я" * 5500)])
        for i in range(24)
    ]
    assert await A2ATaskProjection.ensure_task(
        task=Task(id=task_id, context_id=task_id, status=TaskStatus(state=TASK_STATE_WORKING), artifacts=initial),
        company_id=company, session_id=task_id, flow_id="search", owner_user_id="reader",
    )
    service = A2ATaskProjectionService(redis_client=di.redis_client)
    expected = "Сохранить текст и порядок 🙂\n" * 12

    async def source():
        for ch in expected:
            yield TaskArtifactUpdateEvent(
                task_id=task_id, context_id=task_id, append=True,
                artifact=Artifact(artifact_id="answer", name="response", parts=[Part(text=ch)]),
            )
        yield _status_event(state=TASK_STATE_COMPLETED, task_id=task_id, context_id=task_id)

    written = []
    async with buffered_stream(source()) as events:
        async for event in events:
            written.append(await service.publish(company_id=company, event=event))
    assert 2 < len(written) < len(expected) // 4
    first = written[0]
    assert isinstance(first, TaskArtifactUpdateEvent) and first.artifact.parts[0].text == expected[0]
    task, sequence = await A2ATaskProjection.require_any_task_with_sequence(company_id=company, task_id=task_id)
    assert sequence == len(written) and task.status.state == TASK_STATE_COMPLETED
    assert list(task.artifacts[:-1]) == initial
    assert "".join(p.text for p in task.artifacts[-1].parts) == expected
    assert await A2ATaskProjection.rebuild_task(company_id=company, task_id=task_id) == task
    resumed = EventSubscriber(di.redis_client).updates(
        company_id=company, task_id=task_id, after_sequence=1, timeout=1.5,
    )
    assert [event async for event in resumed] == written[1:]


@pytest.mark.asyncio
async def test_committed_event_is_leased_and_republished_after_redis_failure(
    di, unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import timedelta

    from a2a.helpers.proto_helpers import new_data_part
    from oxyde import atomic

    from apps.flows.src.models.a2a_projection import A2ATaskEvent
    from core.utils.time import utcnow

    company = f"outbox-{unique_id}"
    task_id = str(uuid.uuid4())
    service = A2ATaskProjectionService(redis_client=di.redis_client)
    assert await A2ATaskProjection.ensure_task(
        task=Task(id=task_id, context_id=task_id, status=TaskStatus(state=TASK_STATE_WORKING)),
        company_id=company, session_id=task_id, flow_id="search", owner_user_id="me",
    )
    event = TaskArtifactUpdateEvent(
        task_id=task_id, context_id=task_id, append=True,
        artifact=Artifact(artifact_id="answer", name="response", parts=[new_data_part({"score": 1 / 65})]),
    )
    attempts: list[str] = []
    publish = di.redis_client.publish

    async def interrupt_once(channel: str, message: str) -> int:
        attempts.append(message)
        if len(attempts) == 1:
            raise ConnectionError("interrupted after commit")
        return await publish(channel, message)

    monkeypatch.setattr(di.redis_client, "publish", interrupt_once)
    with pytest.raises(ConnectionError, match="after commit"):
        await service.publish(company_id=company, event=event)
    stored, = await A2ATaskProjection.list_events_after_sequence_asc(
        company_id=company, task_id=task_id, after_sequence=0,
    )
    assert stored.published_at is None and stored.sequence == 1
    assert parse_event(attempts[0]) == stored.event
    query = A2ATaskEvent.objects.filter(task_id=task_id, sequence=1)
    # Simulate the passage of time without sleeping. Isolate lease updates from
    # the running worker and other tests that use the same test stack.
    async with atomic(using="flows"):
        expired_at = utcnow() - timedelta(days=365)
        assert await query.update(returning=False, created_at=expired_at) == 1
        leased, = await A2ATaskEvent.reserve_pending_events_by_created_at_asc(limit=1)
        assert leased.task_id == task_id and leased.publish_lease_until is not None
        assert all(row.task_id != task_id for row in await A2ATaskEvent.reserve_pending_events_by_created_at_asc(limit=1))
        assert await query.update(returning=False, publish_lease_until=expired_at) == 1
        assert await service.recover_unpublished(limit=1) == 1
        delivered = await query.get()
        assert delivered.published_at and delivered.publish_lease_until is None
    assert len(attempts) == 2 and parse_event(attempts[1]) == stored.event
    task, cursor = await A2ATaskProjection.require_any_task_with_sequence(company_id=company, task_id=task_id)
    assert cursor == 1 and task.artifacts[0] == event.artifact
