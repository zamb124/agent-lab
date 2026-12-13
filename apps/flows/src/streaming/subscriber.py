"""
EventSubscriber - подписка на A2A события из Redis Pub/Sub.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing, suppress

from a2a.types import (
    TaskStatusUpdateEvent,
)

from apps.flows.src.models.a2a_projection import A2ATaskProjection
from core.a2a import (
    a2a_task_state_to_platform,
    is_interrupted_a2a_task_state,
    is_terminal_a2a_task_state,
    mapping_from_struct,
    stream_response_from_json_dict,
)
from core.clients.redis_client import RedisClient
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.background import run_with_log_context

from .base import StreamEvent


def _closes_input_turn(metadata: JsonObject) -> bool:
    interrupt_value = metadata.get("platform_interrupt")
    if interrupt_value is None:
        return False
    platform_interrupt = require_json_object(interrupt_value, "metadata.platform_interrupt")
    body_value = platform_interrupt.get("body")
    if body_value is None:
        return False
    body = require_json_object(body_value, "metadata.platform_interrupt.body")
    return body.get("kind") in ("operator_task", "handoff")


def _event_metadata(event: TaskStatusUpdateEvent) -> JsonObject:
    if not event.HasField("metadata"):
        return {}
    return mapping_from_struct(event.metadata)


def parse_event(data: str) -> StreamEvent:
    """Канал задачи передаёт только обновления внутри StreamResponse."""
    stream = stream_response_from_json_dict(parse_json_object(data, "StreamEvent"))
    if stream.HasField("status_update"):
        return stream.status_update
    if stream.HasField("artifact_update"):
        return stream.artifact_update
    raise ValueError("A2A task stream requires statusUpdate or artifactUpdate")


def is_final_event(event: StreamEvent, *, honor_client_tools_wait: bool = False) -> bool:
    """
    Финальное событие — TaskStatusUpdateEvent с terminal/interrupted state.

    honor_client_tools_wait=True (SubscribeToTask/tail): парковка client_tools не финал —
    волну резюмит Desktop или sweeper дедлайна без действий пользователя, продолжение
    придёт на тот же stream. Для SSE хода (False) парковка — финал: стрим закрывается.
    """
    if not isinstance(event, TaskStatusUpdateEvent):
        return False
    if not event.HasField("status"):
        return False
    state = event.status.state
    metadata = _event_metadata(event)
    platform_state = a2a_task_state_to_platform(state)

    if platform_state == "input-required":
        if _closes_input_turn(metadata):
            return True
        if metadata.get("platform_oauth_continue") is True:
            return False
        if honor_client_tools_wait and metadata.get("platform_client_tools_continue") is True:
            return False
        return True

    if is_terminal_a2a_task_state(state):
        return True
    if is_interrupted_a2a_task_state(state):
        return True
    return False


def event_platform_sequence(event: StreamEvent) -> int:
    sequence = mapping_from_struct(event.metadata).get("platformSequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise ValueError("A2A event metadata.platformSequence must be a positive int")
    return sequence


class EventSubscriber:
    """Живые обновления Task и восстановление пропусков из журнала."""

    def __init__(self, redis_client: RedisClient) -> None:
        self.redis: RedisClient = redis_client

    async def subscribe(
        self,
        task_id: str,
        timeout: float = 300.0,
        ready_event: asyncio.Event | None = None,
        *,
        after_sequence: int = 0,
        honor_client_tools_wait: bool = False,
    ) -> AsyncGenerator[StreamEvent, None]:
        if after_sequence < 0:
            raise ValueError("after_sequence must be >= 0")
        channel = f"stream:{task_id}"
        messages = self.redis.subscribe(channel, timeout=timeout, ready_event=ready_event)
        async with aclosing(messages):
            async for message in messages:
                event = parse_event(message)
                if event.task_id != task_id:
                    raise ValueError("A2A stream taskId does not match subscription")
                sequence = event_platform_sequence(event)
                if sequence <= after_sequence:
                    continue
                after_sequence = sequence
                yield event
                if is_final_event(event, honor_client_tools_wait=honor_client_tools_wait):
                    return

    async def updates(
        self,
        *,
        company_id: str,
        task_id: str,
        after_sequence: int,
        timeout: float,
        honor_client_tools_wait: bool = False,
    ) -> AsyncGenerator[StreamEvent, None]:
        """Сначала открыть Redis, затем дочитать журнал. Между ними нет окна потери."""
        ready = asyncio.Event()
        live = self.subscribe(
            task_id,
            timeout,
            ready,
            after_sequence=after_sequence,
            honor_client_tools_wait=honor_client_tools_wait,
        )

        async def first_update() -> StreamEvent | None:
            try:
                return await anext(live, None)
            finally:
                # Ошибка подключения также должна разбудить ожидающего.
                ready.set()

        async with aclosing(live):
            first = run_with_log_context(
                first_update(), name="flows.stream.first_update", background_kind="subscription"
            )
            try:
                _ = await ready.wait()
                cursor = after_sequence
                pending = await A2ATaskProjection.list_events_after_sequence_asc(
                    company_id=company_id,
                    task_id=task_id,
                    after_sequence=cursor,
                )
                ended = False
                while True:
                    for stored in pending:
                        if stored.sequence != cursor + 1:
                            raise RuntimeError(f"A2A ledger gap after {task_id}:{cursor}")
                        cursor = stored.sequence
                        yield stored.event
                        if is_final_event(
                            stored.event, honor_client_tools_wait=honor_client_tools_wait
                        ):
                            return
                    if ended:
                        raise TimeoutError(f"A2A stream ended before final status for {task_id}")
                    event = await first if first is not None else await anext(live, None)
                    first = None
                    ended = event is None
                    pending = []
                    if event is not None:
                        sequence = event_platform_sequence(event)
                        if sequence <= cursor:
                            continue
                        if sequence == cursor + 1:
                            cursor = sequence
                            yield event
                            if is_final_event(
                                event, honor_client_tools_wait=honor_client_tools_wait
                            ):
                                return
                            continue
                    # Пропуск или таймаут Redis. Финальный commit мог остаться без публикации.
                    pending = await A2ATaskProjection.list_events_after_sequence_asc(
                        company_id=company_id,
                        task_id=task_id,
                        after_sequence=cursor,
                    )
                    if event is not None and (
                        not pending or pending[-1].sequence < event_platform_sequence(event)
                    ):
                        raise RuntimeError(f"A2A event ahead of ledger for {task_id}")

            finally:
                if first is not None:
                    _ = first.cancel()
                    with suppress(asyncio.CancelledError):
                        _ = await first


__all__ = ["EventSubscriber", "parse_event", "is_final_event"]
