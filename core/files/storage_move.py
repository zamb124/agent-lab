"""Перенос файлов компании между хранилищами. Повтор батча безопасен."""

from __future__ import annotations

from datetime import datetime, timezone

from core.errors.boundary import PlatformNotFoundError, PlatformUnavailableError
from core.files.image_variants.variants import variant_family_keys
from core.files.models import FileRecord
from core.files.object_storage import PLATFORM_STORAGE_ID, ObjectStorage, ObjectStorageState
from core.files.object_store.pool import client_for
from core.files.object_store.resolved import (
    ResolvedStorage,
    resolve_company_storage,
    resolve_platform_storage,
)
from core.files.object_store.s3_client import S3Client
from core.files.storage_migration import StorageMigration, StorageMigrationState
from core.files.storage_route import StorageRoute

_BATCH = 20


async def _migration_storage(company_id: str, storage_id: str, *, target: bool) -> ResolvedStorage:
    if storage_id == PLATFORM_STORAGE_ID:
        return resolve_platform_storage()
    row = await ObjectStorage.get(storage_id)
    if row is None or row.company_id != company_id:
        raise PlatformUnavailableError("Storage does not belong to the migration company")
    required = ObjectStorageState.ACTIVE if target else ObjectStorageState.DRAINING
    if row.state != required.value:
        raise PlatformUnavailableError(f"Storage {storage_id} is {row.state}")
    return resolve_company_storage(row)


async def _copy_verified(
    source: S3Client, target: S3Client, key: str, expected: str | None,
) -> int:
    info = await source.get_object_metadata(key)
    if info.content_length == 0:
        size, digest = await source.measure_object(key)
        if size or (expected and digest != expected):
            raise ValueError("empty object changed during migration")
        _ = await target.upload_bytes(
            data=b"", key=key, content_type=info.content_type, metadata=info.metadata,
        )
    else:
        upload_id = await target.create_multipart_upload(
            key, content_type=info.content_type, metadata=info.metadata,
        )
        parts: list[tuple[int, str]] = []

        async def write_part(data: bytes) -> None:
            number = len(parts) + 1
            etag = await target.upload_part(key, upload_id=upload_id, part_number=number, data=data)
            parts.append((number, etag))

        committed = False
        try:
            size, digest = await source.measure_object(key, write_part=write_part)
            if size != info.content_length or (expected and digest != expected):
                raise ValueError("source size or checksum mismatch during migration")
            await target.complete_multipart_upload(key, upload_id=upload_id, parts=parts)
            committed = True
        finally:
            if not committed:
                await target.abort_multipart_upload(key, upload_id=upload_id)
    if await target.measure_object(key) != (size, digest):
        raise ValueError("destination size or checksum mismatch during migration")
    return size


async def _move_file(record: FileRecord, migration: StorageMigration) -> int:
    origin = await _migration_storage(migration.company_id, migration.source_storage_id, target=False)
    destination = await _migration_storage(migration.company_id, migration.target_storage_id, target=True)
    if origin.endpoint_url.rstrip("/") == destination.endpoint_url.rstrip("/") and origin.bucket_name == destination.bucket_name:
        raise PlatformUnavailableError("Source and destination are the same bucket")
    source = await client_for(origin)
    target = await client_for(destination)
    family_keys = [record.s3_key, *variant_family_keys(record)]
    total_bytes = 0
    for key in family_keys:
        total_bytes += await _copy_verified(
            source, target, key, record.checksum if key == record.s3_key else None,
        )
    claimed = await FileRecord.claim_storage_move(
        record.file_id,
        company_id=migration.company_id,
        checksum=record.checksum,
        source_storage_id=migration.source_storage_id,
        target_storage_id=migration.target_storage_id,
        s3_key=record.s3_key,
    )
    if not claimed:
        return 0
    for key in family_keys:
        _ = await source.delete_file(key)
    return total_bytes


async def run_storage_migration_batch(storage_migration_id: str) -> StorageMigration:
    migration = await StorageMigration.get(storage_migration_id)
    if migration is None:
        raise PlatformNotFoundError(f"storage migration not found: {storage_migration_id}")
    if migration.state != StorageMigrationState.RUNNING.value:
        return migration
    rows = await FileRecord.list_alive_for_storage_by_file_id_asc(
        migration.source_storage_id,
        company_id=migration.company_id,
        created_before=migration.created_at,
        limit=_BATCH,
    )
    moved_bytes = 0
    try:
        for record in rows:
            moved_bytes += await _move_file(record, migration)
    except Exception as exc:
        migration.last_error = str(exc)
        migration.state = StorageMigrationState.FAILED.value
        migration.updated_at = datetime.now(timezone.utc)
        _ = await StorageMigration.set(migration)
        raise
    remaining = await FileRecord.count_for_storage(
        migration.source_storage_id, company_id=migration.company_id, created_before=migration.created_at
    )
    migration.files_moved = migration.files_total - remaining
    migration.bytes_moved += moved_bytes
    migration.cursor = rows[-1].file_id if rows else migration.cursor
    migration.last_error = None
    migration.updated_at = datetime.now(timezone.utc)
    if remaining == 0:
        migration.state = StorageMigrationState.COMPLETED.value
    if remaining == 0 and migration.source_storage_id != PLATFORM_STORAGE_ID:
        routes = await StorageRoute.list_unordered_for_storage(migration.source_storage_id)
        if not routes:
            source = await ObjectStorage.get(migration.source_storage_id)
            if source is not None:
                source.state = ObjectStorageState.RETIRED.value
                source.updated_at = migration.updated_at
                _ = await ObjectStorage.set(source)
    _ = await StorageMigration.set(migration)
    return migration
