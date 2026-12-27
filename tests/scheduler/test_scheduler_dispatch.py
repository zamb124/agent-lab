"""Dispatch through Taskiq using a private in-memory queue."""

import asyncio
import os
from datetime import timedelta
from pathlib import Path
from typing import override

import pytest
from taskiq import Context, InMemoryBroker, TaskiqDepends, TaskiqMessage
from taskiq.abc.schedule_source import ScheduleSource
from taskiq.scheduler.scheduled_task import ScheduledTask

from apps.scheduler import dispatch as scheduler_dispatch
from core.ai.task_names import TASK_SYNC_LLM_MODELS
from core.scheduler import (
    PlatformScheduledTask,
    PlatformScheduleType,
    ScheduledTaskStatus,
    SchedulerService,
)
from core.utils.time import utcnow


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
    row = PlatformScheduledTask(
        company_id="system", schedule_task_id=schedule_task_id, schedule_id="redis-schedule-1",
        task_name=TASK_SYNC_LLM_MODELS.name, target_service="idle", schedule_type=PlatformScheduleType.INTERVAL,
        interval_seconds=60, next_run_at=utcnow() - timedelta(days=1),
    )
    _ = await PlatformScheduledTask.upsert_by_schedule_task_id(row)
    kwargs = {"schedule_task_id": schedule_task_id, "company_id": "system"}
    source = await _dispatch(monkeypatch, TASK_SYNC_LLM_MODELS.name, kwargs)
    updated = await PlatformScheduledTask.by_schedule_task_id(row.company_id, schedule_task_id)
    assert updated is not None and updated.last_run_at is not None
    assert updated.next_run_at == updated.last_run_at + timedelta(seconds=60)
    assert updated.status == ScheduledTaskStatus.PENDING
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


async def test_replaced_binding_cannot_dispatch_or_rewind_clock(
    monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    row = PlatformScheduledTask(
        company_id="system", schedule_task_id=unique_id, schedule_id="redis-schedule-1",
        task_name=TASK_SYNC_LLM_MODELS.name, target_service="idle", schedule_type=PlatformScheduleType.CRON,
        cron="0 9 * * *", timezone="Asia/Tokyo",
    )
    row = await PlatformScheduledTask.upsert_by_schedule_task_id(row)
    sent = utcnow().replace(hour=23, minute=58, second=0, microsecond=0)
    await SchedulerService.record_scheduled_dispatch(row, sent)
    await SchedulerService.record_scheduled_dispatch(row, sent - timedelta(days=1))
    updated = await PlatformScheduledTask.by_schedule_task_id(row.company_id, unique_id)
    assert updated is not None and updated.last_run_at == sent
    assert updated.next_run_at == sent + timedelta(minutes=2)
    assert await PlatformScheduledTask.change_schedule_status(
        updated, ScheduledTaskStatus.PENDING, schedule_id="new", next_run_at=updated.next_run_at,
    )
    await SchedulerService.record_scheduled_dispatch(row, sent + timedelta(days=1))
    kwargs = {"schedule_task_id": unique_id, "company_id": row.company_id}
    source = await _dispatch(monkeypatch, row.task_name, kwargs)
    assert not source.messages and source.events == [("pre", "redis-schedule-1")]
    current = await PlatformScheduledTask.by_schedule_task_id(row.company_id, unique_id)
    assert current is not None and current.schedule_id == "new"
    assert current.last_run_at == sent and current.next_run_at == updated.next_run_at


async def test_cron_forecast_respects_taskiq_minimum_gap_after_late_start(unique_id: str) -> None:
    row = PlatformScheduledTask(
        company_id="system", schedule_task_id=unique_id, schedule_id="late-start",
        task_name=TASK_SYNC_LLM_MODELS.name, target_service="idle", schedule_type=PlatformScheduleType.CRON,
        cron="* * * * *", timezone="UTC",
    )
    row = await PlatformScheduledTask.upsert_by_schedule_task_id(row)
    sent = utcnow().replace(hour=23, minute=59, second=54, microsecond=0)
    await SchedulerService.record_scheduled_dispatch(row, sent)
    updated = await PlatformScheduledTask.by_schedule_task_id(row.company_id, unique_id)
    assert updated is not None and updated.last_run_at == sent
    assert updated.next_run_at == sent + timedelta(minutes=1)


async def test_shutdown_drains_dispatch_before_broker_close(monkeypatch: pytest.MonkeyPatch) -> None:
    task = ScheduledTask(task_name=TASK_SYNC_LLM_MODELS.name, labels={}, args=[], kwargs={}, interval=60)
    source = _Schedule(task)
    broker = InMemoryBroker()
    broker.is_scheduler_process = True
    scheduler = scheduler_dispatch.QueueAwareTaskiqScheduler(broker=broker, sources=[source])
    marker = Path(f"/tmp/linnex-scheduler-{os.getpid()}.ready")
    sending = asyncio.Event()
    release = asyncio.Event()
    events: list[str] = []

    async def dispatch(source: ScheduleSource, task: ScheduledTask) -> None:
        _ = source, task
        events.append("send")
        sending.set()
        _ = await release.wait()
        events.append("record")

    async def close() -> None:
        events.append("close")

    monkeypatch.setattr(scheduler, "_dispatch", dispatch)
    monkeypatch.setattr(broker, "shutdown", close)
    await scheduler.startup()
    try:
        assert marker.exists()
        async with asyncio.TaskGroup() as group:
            _ = group.create_task(scheduler.on_ready(source, task))
            _ = await sending.wait()
            closing = group.create_task(scheduler.shutdown())
            await asyncio.sleep(0)
            try:
                assert not marker.exists()
                assert not closing.done()
                assert events == ["send"]
                await scheduler.on_ready(source, task)
            finally:
                release.set()
        assert events == ["send", "record", "close"]
    finally:
        release.set()
        await scheduler.shutdown()
    assert not marker.exists()
