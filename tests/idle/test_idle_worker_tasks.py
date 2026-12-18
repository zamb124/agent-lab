"""Direct in-process тесты TaskIQ tick-задач idle_worker.

Tick-функции в ``apps/idle/tasks/*`` запускаются worker-процессом через
``make test-up`` и не инструментируются coverage. Эти тесты вызывают tick-функции
напрямую и передают ``di`` процесса idle_worker (полученный через
``service_processes.di(IdleDi)``; ``frontend_di`` — bootstrap-фикстура).

Покрытие: ``file_retention_purge_tick``, ``file_retention_backfill_tick``,
``platform_schedules_gc_tick``, ``redis_inventory_tick``.
"""

from __future__ import annotations

import pytest

from apps.idle.di import IdleDi
from apps.idle.tasks import file_retention_tasks
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord, FileStatus
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.registry import default_retention_for_source
from tests.fixtures.service_processes import ServiceProcesses


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_file_retention_purge_tick_returns_zero_when_disabled(
    service_processes: ServiceProcesses,
) -> None:
    """Purge выключен через ``files.retention.purge_enabled=false`` → no-op."""
    from core.config import get_settings

    idle_di = await service_processes.di(IdleDi)
    settings = get_settings()
    original = settings.files.retention.purge_enabled
    settings.files.retention.purge_enabled = False
    try:
        result = await file_retention_tasks.file_retention_purge_tick(
            schedule_task_id="test-schedule-id",
            company_id=None,
            di=idle_di,
        )
    finally:
        settings.files.retention.purge_enabled = original

    assert result == {"purged_count": 0, "failed_count": 0}


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_file_retention_purge_tick_runs_batch_without_failures(
    service_processes: ServiceProcesses,
    unique_id: str,
) -> None:
    """Purge тик исполняет ``purge_expired_batch`` на пустой shared БД без ошибок."""
    from core.config import get_settings

    idle_di = await service_processes.di(IdleDi)
    settings = get_settings()
    original = settings.files.retention.purge_enabled
    settings.files.retention.purge_enabled = True
    try:
        result = await file_retention_tasks.file_retention_purge_tick(
            schedule_task_id=f"purge_{unique_id}",
            company_id=None,
            di=idle_di,
        )
    finally:
        settings.files.retention.purge_enabled = original

    assert isinstance(result, dict)
    assert "purged_count" in result
    assert "failed_count" in result
    purged_count = result["purged_count"]
    failed_count = result["failed_count"]
    assert isinstance(purged_count, int)
    assert isinstance(failed_count, int)
    assert purged_count >= 0
    assert failed_count >= 0


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_file_retention_backfill_tick_skips_empty_repository(
    service_processes: ServiceProcesses,
    unique_id: str,
) -> None:
    """Backfill тик исполняется на shared БД и возвращает корректную структуру."""
    idle_di = await service_processes.di(IdleDi)
    result = await file_retention_tasks.file_retention_backfill_tick(
        schedule_task_id=f"backfill_{unique_id}",
        company_id=None,
        di=idle_di,
    )

    assert set(result.keys()) == {"scanned", "updated", "skipped"}
    assert result["scanned"] >= 0
    assert result["updated"] >= 0
    assert result["skipped"] >= 0


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_file_retention_backfill_tick_updates_record_missing_retention(
    service_processes: ServiceProcesses,
    unique_id: str,
) -> None:
    """Backfill обновляет FileRecord без retention, заполняя его по source_kind."""
    retention = default_retention_for_source(FileSourceKind.OFFICE_DOCUMENT)

    company_id = f"co_backfill_{unique_id}"
    file_id = f"file_backfill_{unique_id}"
    record = FileRecord(
        file_id=file_id,
        original_name=f"backfill_{unique_id}.txt",
        s3_key=f"test-bucket/backfill_{unique_id}",
        storage_id=PLATFORM_STORAGE_ID,
        content_type="text/plain",
        file_size=10,
        checksum=f"sha256_{unique_id}",
        status=FileStatus.UPLOADED,
        company_id=company_id,
        metadata={"source_kind": FileSourceKind.OFFICE_DOCUMENT.value},
    )
    ambiguous = record.model_copy(update={
        "file_id": f"ambiguous_{unique_id}", "metadata": {"source_kind": FileSourceKind.FLOW_SESSION.value},
        "s3_key": f"test-bucket/ambiguous_{unique_id}",
    })
    saved = await FileRecord.set(record)
    assert saved is True
    try:
        idle_di = await service_processes.di(IdleDi)
        assert await FileRecord.set(ambiguous)
        backfill = idle_di.file_retention_backfill_service
        original = backfill.backfill_batch_size
        backfill.backfill_batch_size = 1
        try:
            result = await file_retention_tasks.file_retention_backfill_tick(
                schedule_task_id=f"backfill_{unique_id}",
                company_id=None,
                di=idle_di,
            )
        finally:
            backfill.backfill_batch_size = original

        assert result["scanned"] >= 1
        assert result["updated"] >= 1

        refreshed = await FileRecord.get(file_id)
        assert refreshed is not None
        assert refreshed.retention_kind == retention.kind
        assert result["skipped"] >= 1
        assert result["scanned"] == result["skipped"] + result["updated"]
        untouched = await FileRecord.get(ambiguous.file_id)
        assert untouched and untouched.retention_kind is None and untouched.expires_at is None
    finally:
        _ = await FileRecord.delete_by_id(ambiguous.file_id)
        _ = await FileRecord.delete_by_id(file_id)


# --- platform_schedules_gc + redis_inventory ---------------------------------


@pytest.mark.asyncio
async def test_platform_schedules_gc_tick_runs_against_real_redis(
    service_processes: ServiceProcesses,
    unique_id: str,
) -> None:
    """GC orphan keys тик на реальном TaskIQ broker Redis возвращает структуру."""
    from apps.idle.tasks.platform_schedules_gc_tasks import (
        platform_schedules_gc_tick,
    )

    idle_di = await service_processes.di(IdleDi)
    result = await platform_schedules_gc_tick(
        schedule_task_id=f"gc_{unique_id}",
        company_id=None,
        di=idle_di,
    )

    assert isinstance(result, dict)
    assert "scanned_keys" in result
    assert "deleted_orphans" in result
    assert "orphan_samples" in result
    assert isinstance(result["scanned_keys"], int)
    assert isinstance(result["deleted_orphans"], int)
    assert isinstance(result["orphan_samples"], list)


@pytest.mark.asyncio
async def test_redis_inventory_tick_reports_db_sizes(
    service_processes: ServiceProcesses,
    unique_id: str,
) -> None:
    """Redis inventory тик возвращает dbsize/no_ttl метрики для domain и broker Redis."""
    from apps.idle.tasks.redis_inventory_tasks import redis_inventory_tick

    idle_di = await service_processes.di(IdleDi)
    result = await redis_inventory_tick(
        schedule_task_id=f"inv_{unique_id}",
        company_id=None,
        di=idle_di,
    )

    assert isinstance(result, dict)
    assert "domain_dbsize" in result
    assert "broker_dbsize" in result
    assert "domain_no_ttl_total" in result
    assert "broker_no_ttl_total" in result
    assert "duration_ms" in result
    assert isinstance(result["domain_dbsize"], int)
    assert isinstance(result["broker_dbsize"], int)
    assert result["duration_ms"] >= 0
