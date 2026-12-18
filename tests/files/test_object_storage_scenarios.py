"""Сценарии двух S3-хранилищ: probe, ротация, chunked, перенос, недоступность, доступ, egress."""

from __future__ import annotations

import hashlib
import uuid

import pytest

from apps.sync.realtime.tasks import _register_platform_file_record_for_call_recording
from core.capabilities.models import CapabilityCallRequest, CapabilityExecutionContext
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
)
from core.clients.documents_client import DocumentsClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.context import reset_context
from core.errors.boundary import (
    PlatformAccessDeniedError,
    PlatformConflictError,
    PlatformUnavailableError,
)
from core.files.chunked_upload import ChunkedUploadService
from core.files.company_storage_service import CompanyStorageService
from core.files.create_spec import FileCreateSpec, FileSourceKind
from core.files.models import FileRecord
from core.files.object_storage import ObjectStorage
from core.files.object_store.gate import FileGate
from core.files.object_store.pool import client_for
from core.files.object_store.principals import (
    AnonymousPrincipal,
    ExecutionPrincipal,
    SignedFileGrant,
    SystemPrincipal,
)
from core.files.object_store.resolver import resolve_storage_id
from core.files.storage_move import run_storage_migration_batch
from tests.files.test_company_object_storage import _bind_company, _ensure_bucket

_EXT = "http://127.0.0.1:19003"
_KEY = "extadmin"
_SECRET = "extadminsecret"



def _spec(kind: str) -> FileCreateSpec:
    retention = "mail_attachment" if kind == "mail_message" else "generated_ephemeral"
    if kind == "sync_call_recording":
        return FileCreateSpec.model_validate(
            {
                "source_kind": kind,
                "source_ref": {"call_id": "call_scenario"},
                "retention": {"kind": "platform_default"},
            }
        )
    if kind == "platform_auxiliary":
        retention = "platform_default"
    return FileCreateSpec.model_validate(
        {
            "source_kind": kind,
            "source_ref": {},
            "retention": {"kind": retention},
        }
    )


async def _connect(service: CompanyStorageService, company_id: str, *, name: str, bucket: str):
    return await service.create(
        company_id,
        name=name,
        provider="seaweedfs",
        endpoint_url=_EXT,
        region_name="us-east-1",
        bucket_name=bucket,
        path_style=True,
        access_key_id=_KEY,
        secret_access_key=_SECRET,
    )


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_probe_rejects_bad_endpoint_without_active_row():
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    service = CompanyStorageService()
    token = _bind_company(company_id)
    try:
        for endpoint, key in (
            ("http://192.0.2.1", _KEY),
            ("http://10.1.2.3", _KEY),
            ("http://seaweedfs.cluster.local", _KEY),
            (_EXT, "not-a-key"),
        ):
            with pytest.raises(ValueError):
                await service.probe(
                    provider="seaweedfs",
                    endpoint_url=endpoint,
                    region_name="us-east-1",
                    bucket_name="ext-a",
                    path_style=True,
                    access_key_id=key,
                    secret_access_key=_SECRET,
                )
        with pytest.raises(ValueError):
            await service.create(
                company_id,
                name="bad",
                provider="seaweedfs",
                endpoint_url=_EXT,
                region_name="us-east-1",
                bucket_name="ext-a",
                path_style=True,
                access_key_id="not-a-key",
                secret_access_key="not-a-secret",
            )
        assert await ObjectStorage.list_by_created_at_asc(company_id) == []
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_rotated_keys_still_read_the_old_file(frontend_di):
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-a")
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    service = CompanyStorageService()
    token = _bind_company(company_id)
    try:
        storage = await _connect(service, company_id, name="ext-a", bucket="ext-a")
        _ = await service.set_route(company_id, source_kind=None, storage_id=storage.storage_id)
        body = b"rotate-me"
        record = await frontend_di.files_service.create(
            _spec("generated_ephemeral"),
            body,
            original_name="rotate.txt",
            content_type="text/plain",
        )
        assert record.storage_id == storage.storage_id
        rotated = await service.rotate_credentials(
            company_id,
            storage.storage_id,
            access_key_id=_KEY,
            secret_access_key=_SECRET,
        )
        assert rotated.credentials_version == storage.credentials_version + 1
        handle = await FileGate().open_record(record, SystemPrincipal(company_id))
        assert await handle.read_bytes() == body
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_chunked_upload_stays_on_the_session_storage(frontend_di):
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-a")
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-b")
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    service = CompanyStorageService()
    token = _bind_company(company_id)
    try:
        first = await _connect(service, company_id, name="ext-a", bucket="ext-a")
        second = await _connect(service, company_id, name="ext-b", bucket="ext-b")
        _ = await service.set_route(company_id, source_kind=None, storage_id=first.storage_id)
        settings = get_settings()
        chunked = ChunkedUploadService(
            files_route_segment="frontend",
            tree=frontend_di.document_tree_service,
            redis_client=frontend_di.redis_client,
            upload_session_ttl_seconds=settings.files.upload_session_ttl_seconds,
            max_upload_bytes=settings.files.max_upload_bytes,
            chunk_size_bytes=settings.files.chunk_size_bytes,
            s3_enabled=settings.s3.enabled,
            s3_bucket_name=settings.s3.bucket_name,
            documents_client=DocumentsClient(ServiceClient()),
            max_source_bytes=settings.sandbox_guest.max_source_bytes,
        )
        body = b"chunked-pinned"
        started = await chunked.init_upload(
            spec=_spec("generated_ephemeral"),
            original_name="chunked.txt",
            content_type="text/plain",
            file_size=len(body),
        )
        _ = await service.set_route(company_id, source_kind=None, storage_id=second.storage_id)
        _ = await chunked.upload_part(started.upload_id, 1, body)
        record = await chunked.complete_upload(started.upload_id)
        assert record.storage_id == first.storage_id
        assert record.checksum == hashlib.sha256(body).hexdigest()
        invalid = await chunked.init_upload(
            spec=_spec("generated_ephemeral"),
            original_name="mismatched.txt",
            content_type="text/plain",
            file_size=len(body),
            content_sha256_hex=hashlib.sha256(b"different").hexdigest(),
        )
        _ = await chunked.upload_part(invalid.upload_id, 1, body)
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            await chunked.complete_upload(invalid.upload_id)
        handle = await FileGate().open(record.file_id, SystemPrincipal(company_id))
        assert await handle.read_bytes() == body
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(60)
async def test_migration_resumes_and_delete_follows_remaining_files(frontend_di, rag_provider_pgvector):
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-a")
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-b")
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    service = CompanyStorageService()
    token = _bind_company(company_id)
    try:
        source = await _connect(service, company_id, name="ext-a", bucket="ext-a")
        target = await _connect(service, company_id, name="ext-b", bucket="ext-b")
        _ = await service.set_route(company_id, source_kind=None, storage_id=source.storage_id)
        digest = ""
        watched = ""
        indexed = ""
        for index in range(21):
            body = f"move-{index}".encode()
            if index == 0:
                body += bytes(get_settings().files.chunk_size_bytes)
            record = await frontend_di.files_service.create(
                _spec("generated_ephemeral"),
                body,
                original_name=f"move-{index}.txt",
                content_type="text/plain",
            )
            assert record.storage_id == source.storage_id
            if index == 0:
                digest = hashlib.sha256(body).hexdigest()
                watched = record.file_id
            if index == 1:
                indexed = record.file_id
        with pytest.raises(PlatformConflictError):
            await service.delete(company_id, source.storage_id)
        migration = await service.start_migration(
            company_id,
            source_storage_id=source.storage_id,
            target_storage_id=target.storage_id,
        )
        first = await run_storage_migration_batch(migration.storage_migration_id)
        assert first.state == "running"
        assert await FileRecord.count_for_storage(source.storage_id, company_id=company_id) > 0
        done = await run_storage_migration_batch(migration.storage_migration_id)
        assert done.state == "completed"
        moved = await FileRecord.get(watched)
        assert moved is not None
        assert moved.storage_id == target.storage_id
        handle = await FileGate().open_record(moved, SystemPrincipal(company_id))
        assert hashlib.sha256(await handle.read_bytes()).hexdigest() == digest
        # The destination differs from the write route. A queued task only has the file ID.
        current = await FileGate().open(indexed, SystemPrincipal(company_id))
        assert current.record.storage_id == target.storage_id
        namespace = f"migrated_{company_id}"
        result = await rag_provider_pgvector.index_file(
            namespace, current, metadata={"company_id": company_id, "document_id": indexed},
        )
        content = await rag_provider_pgvector.get_document_content(namespace, result.document_id)
        assert content is not None and content.markdown == "move-1"
        assert content.metadata["source_checksum"] == current.record.checksum
        assert "s3_key" not in content.metadata and "storage_id" not in content.metadata
        assert await FileRecord.count_for_storage(source.storage_id, company_id=company_id) == 0
        _ = await service.set_route(company_id, source_kind=None, storage_id=target.storage_id)
        await service.delete(company_id, source.storage_id)
        assert await ObjectStorage.get(source.storage_id) is None
        assert await ObjectStorage.get(target.storage_id) is not None
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(90)
async def test_stopped_company_s3_is_unavailable_and_skips_platform(frontend_di):
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-a")
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    service = CompanyStorageService()
    token = _bind_company(company_id)
    try:
        storage = await _connect(service, company_id, name="ext-a", bucket="ext-a")
        _ = await service.set_route(company_id, source_kind=None, storage_id=storage.storage_id)
        existing = await frontend_di.files_service.create(
            _spec("generated_ephemeral"),
            b"already-there",
            original_name="alive.txt",
            content_type="text/plain",
        )
        assert existing.storage_id == storage.storage_id
        company_records = await FileRecord.count_alive(company_id)
        storage.endpoint_url = "http://127.0.0.1:19099"
        storage.credentials_version += 1
        _ = await ObjectStorage.set(storage)
        with pytest.raises(PlatformUnavailableError):
            await frontend_di.files_service.create(
                _spec("generated_ephemeral"),
                b"should-not-land",
                original_name="miss.txt",
                content_type="text/plain",
            )
        handle = await FileGate().open(existing.file_id, SystemPrincipal(company_id))
        with pytest.raises(PlatformUnavailableError):
            _ = await handle.read_bytes()
        assert await FileRecord.count_alive(company_id) == company_records
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_file_gate_denies_foreign_principal_and_opens_public(frontend_di):
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    token = _bind_company(company_id)
    try:
        private = await frontend_di.files_service.create(
            _spec("generated_ephemeral"),
            b"secret",
            original_name="private.txt",
            content_type="text/plain",
        )
        public = await frontend_di.files_service.create(
            FileCreateSpec.model_validate(
                {
                    "source_kind": "platform_auxiliary",
                    "source_ref": {},
                    "retention": {"kind": "platform_default"},
                    "post_create": {"is_public": True},
                }
            ),
            b"public",
            original_name="public.txt",
            content_type="text/plain",
        )
        with pytest.raises(PlatformAccessDeniedError):
            await FileGate().open(
                private.file_id,
                ExecutionPrincipal(company_id="co_other", flow_id="flow"),
            )
        with pytest.raises(PlatformAccessDeniedError):
            await FileGate().open(
                private.file_id,
                SignedFileGrant(file_id="file_other", company_id=company_id),
            )
        opened = await FileGate().open(public.file_id, AnonymousPrincipal())
        assert await opened.read_bytes() == b"public"
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_capability_get_bytes_denies_foreign_file(frontend_di, sandbox_di):
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    token = _bind_company(company_id)
    try:
        record = await frontend_di.files_service.create(
            _spec("generated_ephemeral"),
            b"cap",
            original_name="cap.txt",
            content_type="text/plain",
        )
    finally:
        reset_context(token)
    claims = CapabilityExecutionTokenClaims(
        company_id="co_other",
        user_id="user_other",
        flow_id="flow_other",
        branch_id="main",
        session_id="flow_other:ctx",
        task_id="task",
        context_id="ctx",
        channel="a2a",
        request_id="cap-deny",
        exp=execution_token_exp(300),
    )
    request = CapabilityCallRequest(
        context=CapabilityExecutionContext(
            execution_token=issue_execution_token(claims),
            company_id=claims.company_id,
            user_id=claims.user_id,
            flow_id=claims.flow_id,
            branch_id=claims.branch_id,
            session_id=claims.session_id,
            task_id=claims.task_id,
            context_id=claims.context_id,
            channel=claims.channel,
            request_id=claims.request_id,
        ),
        name="files.get_bytes",
        kwargs={"file_id": record.file_id},
    )
    with pytest.raises(PlatformAccessDeniedError):
        _ = await sandbox_di.capability_registry._files_get_bytes(request)


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_call_recording_egress_pins_storage_id(frontend_di):
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-a")
    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-b")
    company_id = f"co_{uuid.uuid4().hex[:10]}"
    service = CompanyStorageService()
    token = _bind_company(company_id)
    try:
        pinned = await _connect(service, company_id, name="ext-a", bucket="ext-a")
        later = await _connect(service, company_id, name="ext-b", bucket="ext-b")
        _ = await service.set_route(
            company_id,
            source_kind=FileSourceKind.SYNC_CALL_RECORDING,
            storage_id=pinned.storage_id,
        )
        target = await FileGate().egress_target(company_id, FileSourceKind.SYNC_CALL_RECORDING)
        assert target.bucket_name == "ext-a"
        assert target.storage_id == pinned.storage_id
        call_id = f"call_{uuid.uuid4().hex[:8]}"
        recording_id = f"rec_{uuid.uuid4().hex[:8]}"
        key = f"sync-recordings/{company_id}/{call_id}/{recording_id}.mp4"
        client = await client_for(await resolve_storage_id(pinned.storage_id))
        _ = await client.upload_bytes(data=b"recording-bytes", key=key, content_type="video/mp4")
        _ = await service.set_route(
            company_id,
            source_kind=FileSourceKind.SYNC_CALL_RECORDING,
            storage_id=later.storage_id,
        )
        _ = await _register_platform_file_record_for_call_recording(
            files_service=frontend_di.files_service,
            raw_file_id=f"file_{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            channel_id=f"ch_{uuid.uuid4().hex[:8]}",
            call_id=call_id,
            recording_id=recording_id,
            started_by_user_id="user_recording",
            raw_original_name="call.mp4",
            raw_storage_url=f"{_EXT}/{key}",
            storage_id=pinned.storage_id,
            s3=get_settings().s3,
        )
        stored = await FileRecord.objects.filter(company_id=company_id, original_name="call.mp4").all()
        assert len(stored) == 1
        assert stored[0].storage_id == pinned.storage_id
    finally:
        reset_context(token)


@pytest.mark.asyncio
@pytest.mark.timeout(90)
async def test_platform_migration_preserves_illustrations_and_tenant_boundaries(frontend_di):
    from core.files.file_ref import stored_file_ref
    from core.files.object_storage import PLATFORM_STORAGE_ID
    from core.files.reader.engine import read_files_to_envelope
    from core.files.reader.models import ReadFileArgs
    from tests.core.files.golden.bytes import pdf_text_and_embedded_image
    from tests.core.files.golden.store import configure_file_reader_persist

    await _ensure_bucket(_EXT, _KEY, _SECRET, "ext-a")
    company = f"co_{uuid.uuid4().hex[:12]}"
    peer = f"co_{uuid.uuid4().hex[:12]}"
    manager = CompanyStorageService()
    files = frontend_di.files_service
    token = _bind_company(peer)
    try:
        private = await files.create(
            _spec("generated_ephemeral"), b"Other tenant", original_name="other.txt", content_type="text/plain"
        )
    finally:
        reset_context(token)
    token = _bind_company(company)
    try:
        destination = await _connect(manager, company, name="ext-a", bucket="ext-a")
        configure_file_reader_persist(files)
        body = pdf_text_and_embedded_image("ORIGINAL_INVOICE")
        record = await files.create(
            _spec("generated_ephemeral"), body, original_name="invoice.pdf", content_type="application/pdf"
        )
        ref = stored_file_ref(record)
        original = (await read_files_to_envelope([ref], ReadFileArgs(), tool_name="read_file")).files[0]
        assert original.success and original.nested[0].ref
        picture = original.nested[0]
        assert picture.checksum and picture.file_id
        illustration = await files.get(picture.file_id)
        assert illustration.storage_id == PLATFORM_STORAGE_ID and illustration.checksum == picture.checksum
        auxiliary = await files.create(
            _spec("platform_auxiliary"), b"Service", original_name="service.txt", content_type="text/plain"
        )
        migration = await manager.start_migration(
            company, source_storage_id=PLATFORM_STORAGE_ID, target_storage_id=destination.storage_id
        )
        assert migration.files_total == 2
        late = await files.create(
            _spec("generated_ephemeral"), b"Later", original_name="later.txt", content_type="text/plain"
        )
        done = await run_storage_migration_batch(migration.storage_migration_id)
        assert done.state == "completed" and done.files_moved == 2
        assert done.bytes_moved == len(body) + illustration.file_size
        assert (await files.get(picture.file_id)).storage_id == destination.storage_id
        image = await FileGate().open(picture.file_id, SystemPrincipal(company))
        assert hashlib.sha256(await image.read_bytes()).hexdigest() == picture.checksum
        assert await run_storage_migration_batch(migration.storage_migration_id) == done
        for excluded in (private, auxiliary, late):
            assert (await files.get(excluded.file_id)).storage_id == PLATFORM_STORAGE_ID
        moved = await files.get(record.file_id)
        assert moved.storage_id == destination.storage_id and stored_file_ref(moved) == ref
        platform_bucket = await client_for(await resolve_storage_id(PLATFORM_STORAGE_ID))
        assert not await platform_bucket.file_exists(record.s3_key)
        assert not await platform_bucket.file_exists(illustration.s3_key)
        assert await platform_bucket.file_exists(private.s3_key)
        accessible = await FileGate().open(record.file_id, SystemPrincipal(company))
        assert await accessible.read_bytes() == body
        restored = (await read_files_to_envelope([ref], ReadFileArgs(), tool_name="read_file")).files[0]
        assert restored.nested[0].ref == picture.ref and restored.nested[0].checksum == picture.checksum
        assert "ORIGINAL_INVOICE" in restored.results[0].result
        assert picture.ref is not None
        child = (await read_files_to_envelope(
            [ref], ReadFileArgs(refs=[picture.ref]), tool_name="read_file"
        )).files[0]
        assert child.success and child.source_checksum == picture.checksum
        with pytest.raises(PlatformAccessDeniedError):
            await FileGate().open(record.file_id, SystemPrincipal(peer))
    finally:
        reset_context(token)
