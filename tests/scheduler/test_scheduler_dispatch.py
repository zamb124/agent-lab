"""Dispatch through Taskiq using a private in-memory queue."""

from typing import override

import pytest
from taskiq import Context, InMemoryBroker, TaskiqDepends, TaskiqMessage
from taskiq.abc.schedule_source import ScheduleSource
from taskiq.scheduler.scheduled_task import ScheduledTask

from apps.scheduler import dispatch as scheduler_dispatch
from core.ai.task_names import TASK_SYNC_LLM_MODELS


class _Schedule(ScheduleSource):
    def __init__(self, task: ScheduledTask) -> None:
        self.task: ScheduledTask = task
        self.events: list[tuple[str, str]] = []
        self.messages: list[TaskiqMessage] = []

    @override
    async def get_schedules(self) -> list[ScheduledTask]:
        return [self.task]

    @override
    def pre_send(self, task: ScheduledTask) -> None:
        self.events.append(("pre", task.schedule_id))

    @override
    def post_send(self, task: ScheduledTask) -> None:
        self.events.append(("post", task.schedule_id))


async def _dispatch(monkeypatch: pytest.MonkeyPatch, task_name: str, kwargs: dict[str, str]) -> _Schedule:
    task = ScheduledTask(
        task_name=task_name,
        labels={"queue_name": "idle"},
        args=[],
        kwargs=dict(kwargs),
        task_id="taskiq-message-1",
        schedule_id="redis-schedule-1",
        interval=60,
    )
    source = _Schedule(task)
    broker = InMemoryBroker(await_inplace=True)

    task_context: Context = TaskiqDepends()

    @broker.task(task_name=TASK_SYNC_LLM_MODELS.name)
    async def receive(schedule_task_id: str, company_id: str, context: Context = task_context) -> None:
        assert (schedule_task_id, company_id) == (kwargs["schedule_task_id"], kwargs["company_id"])
        source.messages.append(context.message)

    monkeypatch.setattr(scheduler_dispatch, "registered_queue_brokers", lambda: {TASK_SYNC_LLM_MODELS.queue: broker})
    scheduler = scheduler_dispatch.QueueAwareTaskiqScheduler(broker=broker, sources=[source])
    await scheduler.startup()
    try:
        await scheduler.on_ready(source, task)
    finally:
        await scheduler.shutdown()
    return source


@pytest.mark.parametrize("schedule_task_id", ["schedule-id", "canonical-schedule-id"])
async def test_dispatch_forwards_canonical_schedule_task_kwargs(
    monkeypatch: pytest.MonkeyPatch, schedule_task_id: str,
) -> None:
    kwargs = {"schedule_task_id": schedule_task_id, "company_id": "system"}
    source = await _dispatch(monkeypatch, TASK_SYNC_LLM_MODELS.name, kwargs)
    (message,) = source.messages
    assert message.task_name == TASK_SYNC_LLM_MODELS.name
    assert message.task_id == "taskiq-message-1"
    assert message.args == []
    assert message.kwargs == kwargs
    assert message.labels["schedule_id"] == "redis-schedule-1"
    assert source.events == [("pre", "redis-schedule-1"), ("post", "redis-schedule-1")]


async def test_removed_schedule_cannot_dispatch_from_redis_queue_label(monkeypatch: pytest.MonkeyPatch) -> None:
    source = await _dispatch(monkeypatch, "removed_schedule", {})
    assert source.events == []
    assert source.messages == []
