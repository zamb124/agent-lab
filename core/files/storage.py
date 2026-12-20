"""Private S3 + FileRecord persistence."""

from __future__ import annotations

import mimetypes
import uuid
from datetime import UTC, datetime
from pathlib import Path

from core.files.audio_probe import probe_media
from core.files.audio_transcode import (
    resolve_ios_transcode_source,
    transcode_audio_bytes_to_m4a_aac,
)
from core.files.checksum import compute_content_checksum_sha256
from core.files.create_spec import FileSourceKind
from core.files.image_variants.variants import variant_family_keys
from core.files.models import FileRecord, FileStatus
from core.files.object_key import object_key
from core.files.object_store.gate import raise_storage_unavailable
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_for_record, resolve_for_write
from core.files.retention import (
    FileRetentionKind,
    FileRetentionSpec,
    resolve_retention_ttl_seconds,
    retention_expiry,
)
from core.files.urls import files_download_url
from core.logging import get_logger
from core.types import JsonObject

logger = get_logger(__name__)


def stored_file_name(
    original_name: str, content_type: str, *, source_kind: FileSourceKind, keep_exact_name: bool
) -> str:
    if source_kind == FileSourceKind.CODE_AGENT_SOURCE or keep_exact_name or Path(original_name).suffix:
        return original_name
    ext = mimetypes.guess_extension(content_type.strip(), strict=False)
    if ext and not original_name.endswith(ext):
        return f"{original_name}{ext}"
    return original_name


def object_metadata(source_kind: FileSourceKind) -> dict[str, str]:
    """Only bounded transport fields belong in object headers. FileRecord owns provenance."""
    return {"source_kind": source_kind.value}


class FileStorage:
    async def close(self) -> None:
        return None

    async def upload_bytes(
        self,
        *,
        data: bytes,
        original_name: str,
        content_type: str,
        uploaded_by: str | None,
        company_id: str,
        is_public: bool,
        retention_kind: FileRetentionKind,
        ttl_seconds: int,
        metadata: JsonObject | None = None,
        tags: list[str] | None = None,
        content_sha256_hex: str | None = None,
        existing_file_id: str | None = None,
        route_segment: str | None = None,
        source_kind: FileSourceKind,
        keep_exact_name: bool = False,
    ) -> FileRecord:
        if not data and source_kind != FileSourceKind.CODE_AGENT_SOURCE:
            raise ValueError("File is empty.")

        file_id = existing_file_id if existing_file_id else f"file_{uuid.uuid4().hex[:12]}"
        effective_name = stored_file_name(
            original_name, content_type, source_kind=source_kind, keep_exact_name=keep_exact_name
        )

        needs_ios, src_suffix = resolve_ios_transcode_source(content_type, effective_name, data)
        # EBML identifies both voice recordings and video. Never discard a track on upload.
        if (
            needs_ios and source_kind not in {FileSourceKind.DOCUMENT_REVISION, FileSourceKind.CODE_AGENT_SOURCE}
            and (await probe_media(data, src_suffix)).single_audio_track
        ):
            data = await transcode_audio_bytes_to_m4a_aac(data, src_suffix)
            content_sha256_hex = None
            content_type = "audio/mp4"
            stem = Path(effective_name).stem
            if stem == "" or stem == ".":
                stem = "voice"
            effective_name = f"{stem}.m4a"

        checksum = compute_content_checksum_sha256(data)
        if content_sha256_hex is not None and content_sha256_hex != checksum:
            raise ValueError("File checksum mismatch")
        # A renderer may emit different timestamps on redelivery. A retry after PUT
        # but before FileRecord.set must replace the unpublished object in place.
        version = "initial" if existing_file_id else checksum[:16]
        s3_key = object_key(company_id, file_id, version, effective_name)

        resolved = await resolve_for_write(company_id, source_kind)
        s3_client = await client_for(resolved)
        try:
            _ = await s3_client.upload_bytes(
                data=data,
                key=s3_key,
                metadata=object_metadata(source_kind),
                content_type=content_type,
                public=is_public,
            )
        except Exception as exc:
            raise_storage_unavailable(exc)

        created_at = datetime.now(UTC)

        file_record = FileRecord(
            file_id=file_id,
            original_name=effective_name,
            content_type=content_type,
            file_size=len(data),
            storage_id=resolved.storage_id,
            s3_key=s3_key,
            uploaded_by=uploaded_by,
            company_id=company_id,
            is_public=is_public,
            status=FileStatus.READY,
            metadata=metadata or {},
            tags=tags or [],
            checksum=checksum,
            retention_kind=retention_kind,
            created_at=created_at,
            expires_at=retention_expiry(created_at, ttl_seconds),
            download_url=files_download_url(file_id, route_segment=route_segment),
        )
        _ = await FileRecord.set(file_record)
        logger.info(
            "files.file.stored.file_id.original_name.bytes",
            file_id=file_id,
            original_name=effective_name,
            bytes=len(data),
        )
        return file_record

    async def register_s3_object(
        self,
        *,
        s3_key: str,
        storage_id: str,
        original_name: str,
        content_type: str,
        file_size: int,
        uploaded_by: str | None,
        company_id: str,
        is_public: bool,
        retention_kind: FileRetentionKind,
        ttl_seconds: int,
        metadata: JsonObject | None = None,
        tags: list[str] | None = None,
        existing_file_id: str | None = None,
        content_sha256_hex: str | None = None,
        route_segment: str | None = None,
    ) -> FileRecord:
        file_id = existing_file_id if existing_file_id else f"file_{uuid.uuid4().hex[:12]}"
        if file_id == "":
            raise ValueError("existing_file_id cannot be empty")
        created_at = datetime.now(UTC)

        file_record = FileRecord(
            file_id=file_id,
            original_name=original_name,
            content_type=content_type,
            file_size=file_size,
            storage_id=storage_id,
            s3_key=s3_key,
            uploaded_by=uploaded_by,
            company_id=company_id,
            is_public=is_public,
            status=FileStatus.READY,
            metadata=metadata or {},
            tags=tags or [],
            checksum=content_sha256_hex,
            retention_kind=retention_kind,
            created_at=created_at,
            expires_at=retention_expiry(created_at, ttl_seconds),
            download_url=files_download_url(file_id, route_segment=route_segment),
        )
        _ = await FileRecord.set(file_record)
        return file_record

    async def get(self, file_id: str) -> FileRecord | None:
        return await FileRecord.get(file_id)

    async def save(self, file_record: FileRecord) -> FileRecord:
        _ = await FileRecord.set(file_record)
        return file_record

    async def delete(self, file_id: str) -> bool:
        file_record = await self.get(file_id)
        if file_record is None:
            return False
        resolved = await resolve_for_record(file_record)
        s3_client = await client_for(resolved)
        for key in dict.fromkeys([file_record.s3_key, *variant_family_keys(file_record)]):
            if key != "":
                _ = await s3_client.delete_file(key)
        _ = await FileRecord.delete_by_id(file_id)
        return True


def retention_fields_from_spec(retention_spec: FileRetentionSpec) -> tuple[FileRetentionKind, int]:
    kind = retention_spec.kind
    ttl_seconds = resolve_retention_ttl_seconds(retention_spec)
    return kind, ttl_seconds
