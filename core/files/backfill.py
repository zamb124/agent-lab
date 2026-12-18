"""Backfill retention fields for FileRecord rows missing retention metadata."""

from __future__ import annotations

from dataclasses import dataclass

from core.config.models import FilesConfig
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord
from core.files.registry import default_retention_for_source
from core.files.retention import (
    FileRetentionKind,
    FileRetentionSpec,
    resolve_retention_ttl_seconds,
    retention_expiry,
)
from core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RetentionBackfillBatchResult:
    scanned: int
    updated: int
    skipped: int


def _retention_for_backfill(record: FileRecord) -> FileRetentionSpec | None:
    """Do not assign a deletion deadline when the original policy cannot be established."""
    metadata_kind = record.metadata.get("source_kind")
    if record.source_kind and metadata_kind and record.source_kind != metadata_kind:
        return None
    try:
        if record.retention_kind is not None:
            return FileRetentionSpec(kind=FileRetentionKind(record.retention_kind))
        source_kind = FileSourceKind(record.source_kind or metadata_kind)
    except (TypeError, ValueError):
        return None
    # The same origin covers permanent session documents and temporary runtime files.
    if source_kind == FileSourceKind.FLOW_SESSION:
        return None
    return default_retention_for_source(source_kind)


class FileRetentionBackfillService:
    def __init__(self, files: FilesConfig) -> None:
        batch_size = files.retention.backfill_batch_size
        if batch_size <= 0:
            raise ValueError("files.retention.backfill_batch_size must be greater than 0.")
        self.backfill_batch_size: int = batch_size

    async def backfill_batch(
        self, *, limit: int, file_ids: list[str] | None = None,
    ) -> RetentionBackfillBatchResult:
        if limit <= 0:
            raise ValueError("limit must be positive")
        updated = skipped = 0
        # Only skipped rows remain in the result. Never advance by the number of updates.
        while updated < limit:
            size = limit - updated
            records = await FileRecord.list_missing_retention_by_file_id_asc(limit=size, offset=skipped, file_ids=file_ids)
            for record in records:
                retention = _retention_for_backfill(record)
                if retention is None:
                    logger.warning("files.retention.ambiguous", file_id=record.file_id)
                    skipped += 1
                    continue
                ttl_seconds = resolve_retention_ttl_seconds(retention)
                expires_at = record.expires_at or retention_expiry(record.created_at, ttl_seconds)
                if await record.fill_missing_retention(FileRetentionKind(retention.kind), expires_at):
                    updated += 1
                else:
                    skipped += 1
            if len(records) < size:
                break
        if updated:
            logger.info("files.file.retention.backfill.batch", updated_count=updated)
        return RetentionBackfillBatchResult(
            scanned=updated + skipped,
            updated=updated,
            skipped=skipped,
        )
