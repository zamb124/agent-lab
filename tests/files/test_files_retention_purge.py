"""
Retention, backfill и purge для unified Files API.

Backfill/purge — глобальные batch-операции по shared таблице: параллельные
xdist-воркеры обрабатывают строки друг друга. Parallel-safe контракт: ассерты
только по собственной записи (уникальный file_id), сходимость — повторными
batch-вызовами; глобальных чисток БД нет.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from core.config import get_settings
from core.config.models import FilesConfig, FilesRetentionConfig
from core.files.backfill import FileRetentionBackfillService
from core.files.create_spec import FileCreateSpec
from core.files.models import FileRecord, FileStatus
from core.files.purge import FilePurgeService
from core.files.retention import FileRetentionKind, FileRetentionSpec, resolve_retention_ttl_seconds
from tests.fixtures.s3 import require_s3_configured


def _platform_auxiliary_spec(*, is_public: bool = False) -> FileCreateSpec:
    return FileCreateSpec.model_validate(
        {
            "source_kind": "platform_auxiliary",
            "source_ref": {},
            "retention": {"kind": "platform_default"},
            "post_create": {"is_public": is_public},
        }
    )


def test_retention_services_reject_non_positive_batch() -> None:
    broken = FilesConfig.model_construct(
        retention=FilesRetentionConfig.model_construct(
            backfill_batch_size=0,
            purge_batch_size=0,
        )
    )
    with pytest.raises(
        ValueError,
        match="files.retention.backfill_batch_size must be greater than 0.",
    ):
        _ = FileRetentionBackfillService(broken)
    with pytest.raises(
        ValueError,
        match="files.retention.purge_batch_size must be greater than 0.",
    ):
        _ = FilePurgeService(broken)


def test_backfill_keeps_batch_size_from_files_section() -> None:
    files = get_settings().files
    service = FileRetentionBackfillService(files)
    assert service.backfill_batch_size == files.retention.backfill_batch_size


def test_resolve_retention_ttl_permanent_is_zero():
    ttl = resolve_retention_ttl_seconds(FileRetentionSpec(kind=FileRetentionKind.PERMANENT))
    assert ttl == 0


def test_resolve_retention_ttl_flow_session_positive():
    ttl = resolve_retention_ttl_seconds(FileRetentionSpec(kind=FileRetentionKind.FLOW_SESSION))
    assert ttl > 0


def test_resolve_retention_ttl_custom_seconds():
    ttl = resolve_retention_ttl_seconds(
        FileRetentionSpec(kind=FileRetentionKind.GENERATED_EPHEMERAL, ttl_seconds=3600)
    )
    assert ttl == 3600


@pytest.mark.asyncio
async def test_backfill_sets_retention_fields(app, unique_id: str, frontend_di):
    _ = app
    require_s3_configured()
    record = await frontend_di.files_service.create(
        _platform_auxiliary_spec(),
        f"backfill-{unique_id}".encode("utf-8"),
        original_name=f"backfill-{unique_id}.txt",
        content_type="text/plain",
    )
    stale = record.model_copy(update={"retention_kind": None, "expires_at": None})
    _ = await FileRecord.set(stale)

    backfill = FileRetentionBackfillService(get_settings().files)
    for _ in range(300):
        _ = await backfill.backfill_batch(limit=200)
        loaded = await frontend_di.files_service.get(record.file_id)
        if loaded.retention_kind:
            break

    loaded = await frontend_di.files_service.get(record.file_id)
    assert loaded.retention_kind is not None
    assert loaded.retention_kind != ""


@pytest.mark.asyncio
async def test_purge_deletes_expired_file(app, unique_id: str, frontend_di):
    _ = app
    require_s3_configured()
    record = await frontend_di.files_service.create(
        _platform_auxiliary_spec(),
        f"purge-{unique_id}".encode("utf-8"),
        original_name=f"purge-{unique_id}.txt",
        content_type="text/plain",
    )
    expired_at = datetime.now(UTC) - timedelta(minutes=5)
    expired = record.model_copy(
        update={
            "retention_kind": FileRetentionKind.GENERATED_EPHEMERAL,
            "expires_at": expired_at,
        }
    )
    _ = await FileRecord.set(expired)

    purge = FilePurgeService(get_settings().files)
    purged_own = False
    for _ in range(300):
        _ = await purge.purge_expired_batch()
        try:
            _ = await frontend_di.files_service.get(record.file_id)
        except ValueError:
            purged_own = True
            break
    assert purged_own, f"file {record.file_id} was not purged"

    with pytest.raises(ValueError, match="file not found"):
        await frontend_di.files_service.get(record.file_id)


@pytest.mark.asyncio
async def test_purge_skips_permanent_files(app, unique_id: str, frontend_di):
    _ = app
    require_s3_configured()
    record = await frontend_di.files_service.create(
        _platform_auxiliary_spec(),
        f"permanent-{unique_id}".encode("utf-8"),
        original_name=f"permanent-{unique_id}.txt",
        content_type="text/plain",
    )
    permanent = record.model_copy(
        update={
            "retention_kind": FileRetentionKind.PERMANENT,
            "expires_at": None,
            "status": FileStatus.READY,
        }
    )
    _ = await FileRecord.set(permanent)

    purge = FilePurgeService(get_settings().files)
    _ = await purge.purge_expired_batch()

    loaded = await frontend_di.files_service.get(record.file_id)
    assert loaded.file_id == record.file_id
