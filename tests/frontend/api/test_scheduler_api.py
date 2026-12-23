"""Тесты frontend proxy API для scheduler."""

from __future__ import annotations

from typing import override
from unittest.mock import Mock

import pytest

from apps.idle.tasks.task_names import (
    TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK,
    TASK_CALENDAR_SYNC_TICK,
    TASK_FILE_RETENTION_PURGE_TICK,
    TASK_SPAN_BILLING_SETTLEMENT_TICK,
)
from apps.networkle.tasks.task_names import (
    NETWORKLE_RECONCILE_DAILY_SUMMARY,
)
from apps.rag.tasks.task_names import (
    RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK,
    RAG_CLEANUP_ORPHAN_COMPANY_CHUNKS_TICK,
    RAG_REEMBED_STALE_DOCUMENTS_TICK,
)
from apps.scheduler.config import SchedulerSettings
from apps.scheduler.main import (
    NETWORKLE_RECONCILE_DAILY_SUMMARY_CRON,
    SYSTEM_SCHEDULER_COMPANY_ID,
    ensure_platform_schedules,
)
from core.config.models import (
    BillingConfig,
    BillingSpanSettlementConfig,
    CalendarSyncConfig,
    FilesConfig,
    LLMConfig,
    MailSyncConfig,
    MCPCatalogConfig,
    PaymentProvidersConfig,
    RAGConfig,
)
from core.scheduler.models import (
    PlatformRedisScheduleSnapshot,
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.scheduler.service import SchedulerService


def _settings() -> SchedulerSettings:
    return SchedulerSettings.model_construct(
        calendar_sync=CalendarSyncConfig(enabled=True, cron="*/15 * * * *"),
        mail_sync=MailSyncConfig(enabled=False),
        billing=BillingConfig(),
        llm=LLMConfig(),
        payment_providers=PaymentProvidersConfig(),
        rag=RAGConfig(),
        files=FilesConfig(),
        mcp_catalog=MCPCatalogConfig(),
    )


class _RecordingScheduler(SchedulerService):
    def __init__(self, *, paused_calendar: bool = False) -> None:
        super().__init__(redis_url="", broker_for_queue=Mock(side_effect=AssertionError("Unexpected broker call")))
        self.created_requests: list[PlatformScheduleCreateRequest] = []
        self.resumed_schedule_task_id: str | None = None
        self.paused_calendar = paused_calendar

    @override
    async def create(
        self, company_id: str, user_id: str | None, request: PlatformScheduleCreateRequest,
    ) -> PlatformScheduledTask:
        assert company_id == SYSTEM_SCHEDULER_COMPANY_ID and user_id is None
        self.created_requests.append(request)
        n = len(self.created_requests)
        return PlatformScheduledTask(
            schedule_task_id=f"task-{n}", schedule_id=f"schedule-{n}", company_id=company_id,
            target_service=request.target_service, task_name=request.task_name,
            schedule_type=request.schedule_type, cron=request.cron,
        )

    @override
    async def list(self, company_id: str, filters: PlatformScheduleFilter) -> list[PlatformScheduledTask]:
        assert company_id == SYSTEM_SCHEDULER_COMPANY_ID
        if not self.paused_calendar or filters.task_name != TASK_CALENDAR_SYNC_TICK.name:
            return []
        return [self._calendar(ScheduledTaskStatus.PAUSED)]

    @staticmethod
    def _calendar(status: ScheduledTaskStatus) -> PlatformScheduledTask:
        return PlatformScheduledTask(
            schedule_task_id="paused-1", company_id=SYSTEM_SCHEDULER_COMPANY_ID, target_service="flows",
            schedule_id="schedule-2" if status == ScheduledTaskStatus.PENDING else None,
            task_name=TASK_CALENDAR_SYNC_TICK.name, status=status,
            schedule_type=PlatformScheduleType.CRON, cron="*/15 * * * *",
            payload={"schedule_task_id": "paused-1", "company_id": SYSTEM_SCHEDULER_COMPANY_ID},
        )

    @override
    async def resume(self, company_id: str, schedule_task_id: str) -> PlatformScheduledTask:
        assert company_id == SYSTEM_SCHEDULER_COMPANY_ID
        self.resumed_schedule_task_id = schedule_task_id
        return self._calendar(ScheduledTaskStatus.PENDING)

    @override
    async def get_redis_snapshot(self, company_id: str, schedule_task_id: str) -> PlatformRedisScheduleSnapshot:
        assert company_id == SYSTEM_SCHEDULER_COMPANY_ID
        return PlatformRedisScheduleSnapshot(
            schedule_task_id=schedule_task_id, company_id=company_id, schedule_id="schedule-2",
            exists_in_redis=True, status=ScheduledTaskStatus.PENDING, task_name=TASK_CALENDAR_SYNC_TICK.name,
            cron="*/15 * * * *", kwargs={"schedule_task_id": schedule_task_id, "company_id": company_id},
        )


@pytest.mark.asyncio
async def test_scheduler_startup_creates_calendar_sync_schedule_when_missing() -> None:
    fake_service = _RecordingScheduler()
    await ensure_platform_schedules(fake_service, _settings())

    assert len(fake_service.created_requests) == 7
    names = {r.task_name for r in fake_service.created_requests}
    assert names == {
        TASK_CALENDAR_SYNC_TICK.name,
        TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK.name,
        TASK_FILE_RETENTION_PURGE_TICK.name,
        RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK.name,
        RAG_REEMBED_STALE_DOCUMENTS_TICK.name,
        RAG_CLEANUP_ORPHAN_COMPANY_CHUNKS_TICK.name,
        NETWORKLE_RECONCILE_DAILY_SUMMARY.name,
    }
    by_name = {r.task_name: r for r in fake_service.created_requests}
    assert by_name[RAG_REEMBED_STALE_DOCUMENTS_TICK.name].queue_name == "rag"
    assert by_name[RAG_REEMBED_STALE_DOCUMENTS_TICK.name].target_service == "rag"
    assert by_name[TASK_CALENDAR_SYNC_TICK.name].schedule_type == PlatformScheduleType.CRON
    assert by_name[TASK_CALENDAR_SYNC_TICK.name].cron == "*/15 * * * *"
    assert (
        by_name[TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK.name].schedule_type
        == PlatformScheduleType.CRON
    )
    assert by_name[TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK.name].cron == "*/15 * * * *"
    assert (
        by_name[RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK.name].schedule_type == PlatformScheduleType.CRON
    )
    assert by_name[NETWORKLE_RECONCILE_DAILY_SUMMARY.name].queue_name == "networkle_summary"
    assert by_name[NETWORKLE_RECONCILE_DAILY_SUMMARY.name].cron == NETWORKLE_RECONCILE_DAILY_SUMMARY_CRON


@pytest.mark.asyncio
async def test_scheduler_startup_resumes_paused_calendar_sync_schedule() -> None:
    fake_service = _RecordingScheduler(paused_calendar=True)
    await ensure_platform_schedules(fake_service, _settings())

    assert fake_service.resumed_schedule_task_id == "paused-1"
    names = [request.task_name for request in fake_service.created_requests]
    assert TASK_CALENDAR_SYNC_TICK.name not in names
    assert names.count(TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK.name) == 1


@pytest.mark.asyncio
async def test_scheduler_startup_creates_span_billing_schedule_when_enabled() -> None:
    settings = _settings()
    settings.calendar_sync = CalendarSyncConfig(enabled=False, sync_meeting_reminder_enabled=False)
    settings.billing = BillingConfig(
        span_settlement=BillingSpanSettlementConfig(enabled=True, cron="*/5 * * * *"),
    )
    fake_service = _RecordingScheduler()
    await ensure_platform_schedules(fake_service, settings)

    span_reqs = [
        r
        for r in fake_service.created_requests
        if r.task_name == TASK_SPAN_BILLING_SETTLEMENT_TICK.name
    ]
    assert len(span_reqs) == 1
    assert span_reqs[0].schedule_type == PlatformScheduleType.CRON
    assert span_reqs[0].cron == "*/5 * * * *"
    assert span_reqs[0].queue_name == "idle"
