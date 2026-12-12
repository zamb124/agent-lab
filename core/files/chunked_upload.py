"""Chunked file upload sessions (S3 multipart + Redis session state)."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Awaitable, Callable

from pydantic import Field

from core.clients.documents_client import DocumentsClient
from core.clients.redis_client import RedisClient, RedisOperationError
from core.context import require_active_company, require_context
from core.documents.tree_service import DocumentTreeService
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.models import FileRecord
from core.files.object_key import object_key
from core.files.object_store.gate import FileGate
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_storage_id
from core.files.object_store.s3_client import S3Client
from core.files.service import FilesService, RagIndexHook
from core.files.storage import original_name_with_extension, to_ascii_s3_metadata
from core.files.urls import normalize_files_route_segment
from core.logging import get_logger
from core.models import StrictBaseModel
from core.sandbox.guest.source_budget import assert_code_agent_source_upload_fits
from core.types import JsonObject

logger = get_logger(__name__)

FileTenantResolver = Callable[[FileSourceKind, FileSourceRef], Awaitable[str | None]]
"""Резолвер tenant-компании файла по источнику; None — tenant активной компании."""

_UPLOAD_SESSION_KEY_PREFIX = "files:upload:"


class ChunkedUploadPartRecord(StrictBaseModel):
    part_number: int = Field(ge=1)
    etag: str
    size: int = Field(ge=1)


class ChunkedUploadSession(StrictBaseModel):
    upload_id: str
    file_id: str
    company_id: str
    user_id: str
    storage_id: str
    s3_key: str
    s3_upload_id: str
    original_name: str
    content_type: str
    file_size: int = Field(ge=1)
    chunk_size_bytes: int = Field(ge=1)
    bytes_received: int = Field(default=0, ge=0)
    parts: list[ChunkedUploadPartRecord] = Field(default_factory=list)
    spec_json: str
    content_sha256_hex: str | None = None
    files_route_segment: str = Field(min_length=1)
    source_kind: str


class ChunkedUploadInitResult(StrictBaseModel):
    upload_id: str
    file_id: str
    chunk_size_bytes: int
    file_size: int


def _session_redis_key(upload_id: str) -> str:
    return f"{_UPLOAD_SESSION_KEY_PREFIX}{upload_id}"


def _source_kind_wire(source_kind: FileSourceKind | str) -> str:
    return FileSourceKind(source_kind).value


class ChunkedUploadService:
    """Init / part / complete / abort для больших файлов через S3 multipart."""

    def __init__(
        self,
        *,
        files_route_segment: str,
        tree: DocumentTreeService,
        redis_client: RedisClient,
        upload_session_ttl_seconds: int,
        max_upload_bytes: int,
        chunk_size_bytes: int,
        s3_enabled: bool,
        s3_bucket_name: str | None,
        rag_index_hook: RagIndexHook | None = None,
        documents_client: DocumentsClient,
        max_source_bytes: int,
        tenant_resolver: FileTenantResolver | None = None,
    ) -> None:
        self._files_route_segment: str = normalize_files_route_segment(files_route_segment)
        self._tree: DocumentTreeService = tree
        self._redis: RedisClient = redis_client
        self._upload_session_ttl_seconds: int = upload_session_ttl_seconds
        self._max_upload_bytes: int = max_upload_bytes
        self._chunk_size_bytes: int = chunk_size_bytes
        self._s3_enabled: bool = s3_enabled
        self._s3_bucket_name: str | None = s3_bucket_name
        self._documents: DocumentsClient = documents_client
        self._max_source_bytes: int = max_source_bytes
        self._tenant_resolver: FileTenantResolver | None = tenant_resolver
        self._files: FilesService = FilesService(
            files_route_segment=self._files_route_segment,
            tree=tree,
            rag_index_hook=rag_index_hook,
        )

    async def _client_for_session(self, session: ChunkedUploadSession) -> S3Client:
        return await client_for(await resolve_storage_id(session.storage_id))

    async def init_upload(
        self,
        *,
        spec: FileCreateSpec,
        original_name: str,
        content_type: str,
        file_size: int,
        content_sha256_hex: str | None = None,
        route_segment: str | None = None,
    ) -> ChunkedUploadInitResult:
        if not self._s3_enabled or not self._s3_bucket_name:
            raise RuntimeError("S3 is not configured")
        if file_size <= 0:
            raise ValueError("file_size must be > 0")
        if file_size > self._max_upload_bytes:
            raise ValueError(
                f"file_size {file_size} exceeds max_upload_bytes {self._max_upload_bytes}"
            )
        if content_type.strip() == "":
            raise ValueError("content_type is required")
        await assert_code_agent_source_upload_fits(
            spec,
            documents=self._documents,
            incoming_bytes=file_size,
            max_bytes=self._max_source_bytes,
        )

        context = require_context()
        company_id = require_active_company().company_id
        if company_id == "":
            raise ValueError("active company is required for chunked upload")
        if spec.source_ref.channel_id:
            # Канало-связанный upload — объектная операция владельца kind:
            # без tenant-resolver процесс не может ни проверить доступ, ни
            # разместить файл в tenant канала — fail-closed (files.mdc).
            if self._tenant_resolver is None:
                raise ValueError(
                    "channel-bound upload requires a tenant resolver in this process"
                )
            resolved_tenant = await self._tenant_resolver(spec.source_kind, spec.source_ref)
            if resolved_tenant is not None and resolved_tenant != "":
                company_id = resolved_tenant
        elif self._tenant_resolver is not None:
            resolved_tenant = await self._tenant_resolver(spec.source_kind, spec.source_ref)
            if resolved_tenant is not None and resolved_tenant != "":
                company_id = resolved_tenant
        user_id = context.user.user_id
        files_route_segment = (
            normalize_files_route_segment(route_segment)
            if route_segment is not None
            else self._files_route_segment
        )

        file_id = f"file_{uuid.uuid4().hex[:12]}"
        upload_id = f"upl_{uuid.uuid4().hex}"
        keep_exact = spec.keep_exact_name or spec.source_kind is FileSourceKind.CODE_AGENT_SOURCE
        effective_name = (
            original_name
            if keep_exact
            else original_name_with_extension(original_name, content_type)
        )
        s3_key = object_key(company_id, file_id, uuid.uuid4().hex[:16], effective_name)

        metadata: JsonObject = dict(spec.metadata) if spec.metadata else {}
        metadata["source_kind"] = _source_kind_wire(spec.source_kind)
        s3_metadata = to_ascii_s3_metadata(metadata)

        source_kind = FileSourceKind(spec.source_kind)
        resolved, s3_client = await FileGate().client_for_write(company_id, source_kind)
        s3_upload_id = await s3_client.create_multipart_upload(
            s3_key,
            content_type=content_type,
            metadata=s3_metadata,
        )

        session = ChunkedUploadSession(
            upload_id=upload_id,
            file_id=file_id,
            company_id=company_id,
            user_id=user_id,
            storage_id=resolved.storage_id,
            s3_key=s3_key,
            s3_upload_id=s3_upload_id,
            original_name=effective_name,
            content_type=content_type,
            file_size=file_size,
            chunk_size_bytes=self._chunk_size_bytes,
            bytes_received=0,
            parts=[],
            spec_json=spec.model_dump_json(),
            content_sha256_hex=content_sha256_hex,
            files_route_segment=files_route_segment,
            source_kind=_source_kind_wire(source_kind),
        )
        await self._save_session(session)
        return ChunkedUploadInitResult(
            upload_id=upload_id,
            file_id=file_id,
            chunk_size_bytes=self._chunk_size_bytes,
            file_size=file_size,
        )

    async def upload_part(
        self,
        upload_id: str,
        part_number: int,
        data: bytes,
    ) -> ChunkedUploadPartRecord:
        session = await self._load_session(upload_id)
        self._assert_session_owner(session)

        if part_number < 1:
            raise ValueError("part_number must be >= 1")
        expected_number = len(session.parts) + 1
        if part_number != expected_number:
            raise ValueError(
                f"part_number must be sequential: expected {expected_number}, got {part_number}"
            )
        if len(data) == 0:
            raise ValueError("empty part body")

        remaining = session.file_size - session.bytes_received
        if remaining <= 0:
            raise ValueError("all bytes already received")
        if len(data) > remaining:
            raise ValueError(f"part size {len(data)} exceeds remaining bytes {remaining}")
        is_last = len(data) == remaining
        if not is_last and len(data) != session.chunk_size_bytes:
            raise ValueError(
                f"non-final part must be exactly {session.chunk_size_bytes} bytes, got {len(data)}"
            )

        s3_client = await self._client_for_session(session)
        etag = await s3_client.upload_part(
            session.s3_key,
            upload_id=session.s3_upload_id,
            part_number=part_number,
            data=data,
        )
        part = ChunkedUploadPartRecord(
            part_number=part_number,
            etag=etag,
            size=len(data),
        )
        session.parts.append(part)
        session.bytes_received += len(data)
        await self._save_session(session)
        return part

    async def complete_upload(self, upload_id: str) -> FileRecord:
        session = await self._load_session(upload_id)
        self._assert_session_owner(session)
        if session.bytes_received != session.file_size:
            raise ValueError(
                f"incomplete upload: received {session.bytes_received} of {session.file_size}"
            )
        if len(session.parts) == 0:
            raise ValueError("complete requires at least one part")

        s3_client = await self._client_for_session(session)
        await s3_client.complete_multipart_upload(
            session.s3_key,
            upload_id=session.s3_upload_id,
            parts=[(part.part_number, part.etag) for part in session.parts],
        )

        checksum = session.content_sha256_hex
        if checksum is None:
            checksum = await self._sha256_s3_object(session)

        spec = FileCreateSpec.model_validate_json(session.spec_json)
        file_record = await self._files.register_s3(
            spec,
            s3_key=session.s3_key,
            storage_id=session.storage_id,
            original_name=session.original_name,
            content_type=session.content_type,
            file_size=session.file_size,
            existing_file_id=session.file_id,
            content_sha256_hex=checksum,
            route_segment=session.files_route_segment,
        )
        await self._delete_session(upload_id)
        return file_record

    async def abort_upload(self, upload_id: str) -> None:
        session = await self._load_session(upload_id)
        self._assert_session_owner(session)
        s3_client = await self._client_for_session(session)
        await s3_client.abort_multipart_upload(
            session.s3_key,
            upload_id=session.s3_upload_id,
        )
        await self._delete_session(upload_id)

    async def _sha256_s3_object(self, session: ChunkedUploadSession) -> str:
        s3_client = await self._client_for_session(session)
        body = await s3_client.open_object_body(session.s3_key)
        hasher = hashlib.sha256()
        try:
            while True:
                chunk = await body.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
        finally:
            body.close()
        return hasher.hexdigest()

    def _assert_session_owner(self, session: ChunkedUploadSession) -> None:
        # Владение — per-user: tenant файла может быть компанией канала,
        # отличной от активной компании загружающего (кросс-компанейский sync).
        user_id = require_context().user.user_id
        if session.user_id != user_id:
            raise ValueError("upload session user mismatch")

    async def _save_session(self, session: ChunkedUploadSession) -> None:
        ttl = self._upload_session_ttl_seconds
        redis = self._redis
        key = _session_redis_key(session.upload_id)
        ok = await redis.set(key, session.model_dump_json(), ttl=ttl)
        if not ok:
            raise RedisOperationError(f"failed to persist upload session {session.upload_id}")

    async def _load_session(self, upload_id: str) -> ChunkedUploadSession:
        if upload_id.strip() == "":
            raise ValueError("upload_id is required")
        redis = self._redis
        raw = await redis.get(_session_redis_key(upload_id))
        if raw is None:
            raise ValueError(f"upload session not found: {upload_id}")
        return ChunkedUploadSession.model_validate_json(raw)

    async def _delete_session(self, upload_id: str) -> None:
        redis = self._redis
        _ = await redis.delete(_session_redis_key(upload_id))


__all__ = [
    "ChunkedUploadInitResult",
    "ChunkedUploadPartRecord",
    "ChunkedUploadService",
    "ChunkedUploadSession",
]
