"""
Тесты работы с файлами через A2A API.

Проверяет:
- Part.raw/url извлекается в память, персистится в S3 на API (file_id + url в state)
- В content сообщения добавляются [FILE]...[/FILE] теги
"""

import base64
import uuid
from typing import Any, Dict

import pytest

from apps.flows.src.durable_execution.manager import DurableWorkflowRuntime
from core.files.file_ref import FileRef
from core.files.models import FileRecord
from tests.files.chunked_upload_helpers import (
    chunked_upload_file,
    platform_auxiliary_upload_spec_json,
)
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.flows._a2a_v1 import A2A_HEADERS
from tests.office.access_helpers import (
    create_private_catalog,
    patch_access_members,
    upload_txt_document,
)


def _msg_with_file(
    text: str,
    file_bytes: bytes,
    file_name: str = "test_file.txt",
    mime_type: str = "text/plain",
    context_id: str | None = None,
) -> Dict[str, Any]:
    """Создаёт A2A Message с текстом и файлом."""
    context_id = context_id or str(uuid.uuid4())
    return {
        "messageId": str(uuid.uuid4()),
        "role": "ROLE_USER",
        "contextId": context_id,
        "parts": [
            {"text": text},
            {
                "raw": base64.b64encode(file_bytes).decode("utf-8"),
                "filename": file_name,
                "mediaType": mime_type,
            },
        ],
    }


def _msg_with_image(
    text: str,
    image_bytes: bytes,
    file_name: str = "image.png",
    context_id: str | None = None,
) -> Dict[str, Any]:
    """Создаёт A2A Message с текстом и изображением."""
    return _msg_with_file(
        text=text,
        file_bytes=image_bytes,
        file_name=file_name,
        mime_type="image/png",
        context_id=context_id,
    )


def _state_files(state: object) -> list[FileRef]:
    if not hasattr(state, "files"):
        raise TypeError("state must expose typed files")
    files = state.files
    if not isinstance(files, list):
        raise TypeError("state.files must be list")
    for item in files:
        if not isinstance(item, FileRef):
            raise TypeError("state.files[] must be FileRef")
    return files


@pytest.fixture
async def flow_id(client):
    """Использует стабильный flow для A2A e2e."""
    _ = client
    return "example_react"


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_raw_delivery_retry_and_new_message(
    client, flow_id, mock_llm_with_queue, auth_headers_system, di, unique_id,
) -> None:
    context_id = str(uuid.uuid4())
    name = f"delivery-{unique_id}.txt"
    message = _msg_with_file(
        "Keep attachment", b"same bytes", name, context_id=context_id,
    )
    session_id = f"{flow_id}:{context_id}"

    async def deliver() -> set[str]:
        mock_llm_with_queue([{"type": "text", "content": "Received"}])
        response = await client.post(
            f"/flows/api/v1/{flow_id}", headers={**A2A_HEADERS, **auth_headers_system},
            json={
                "jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "SendMessage",
                "params": {"message": message},
            },
        )
        assert response.status_code == 200 and "result" in response.json(), response.text
        state = await di.workflow_runtime.get_state(session_id)
        assert state
        file_ids = {ref.file_id for ref in _state_files(state) if ref.file_id}
        assert file_ids
        for file_id in file_ids:
            stored = await di.files_service.get(file_id)
            assert stored.catalog_id and stored.metadata["source_ref"]["session_id"] == session_id
        return file_ids

    initial = await deliver()
    assert len(initial) == 1
    assert await deliver() == initial
    message["messageId"] = str(uuid.uuid4())
    separate = await deliver()
    assert len(initial | separate) == 2


@pytest.mark.asyncio
async def test_concurrent_delivery_conflict_does_not_replace_first_document(
    di, auth_headers_system, unique_id,
) -> None:
    import asyncio

    from core.errors.boundary import PlatformConflictError
    from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
    from core.files.registry import default_retention_for_source

    spec = FileCreateSpec(
        source_kind=FileSourceKind.FLOW_SESSION,
        source_ref=FileSourceRef(
            flow_id="example_react", session_id=f"example_react:{unique_id}",
            message_id=unique_id, delivery_id="attachment-1",
        ),
        retention=default_retention_for_source(FileSourceKind.FLOW_SESSION),
    )

    async def send(data: bytes) -> FileRef:
        record = await di.files_service.create(
            spec, data, original_name=f"{unique_id}.txt", content_type="text/plain",
        )
        assert record.catalog_id
        return FileRef.model_validate(record)

    with service_client_asgi_auth_context(auth_headers_system):
        first, duplicate = await asyncio.gather(send(b"first"), send(b"first"))
        assert first.file_id and first.file_id == duplicate.file_id
        with pytest.raises(PlatformConflictError):
            _ = await send(b"second")
        assert (await send(b"first")).checksum == first.checksum


async def _link_in_chat(
    client, di, flow_id, headers, uri: str, mime: str, *, context_id: str | None = None,
) -> FileRef:
    context_id = context_id or str(uuid.uuid4())
    response = await client.post(
        f"/flows/api/v1/{flow_id}",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "role": "ROLE_USER",
                    "contextId": context_id,
                    "parts": [
                        {"text": "Use this uploaded file"},
                        {"url": uri, "filename": "ignored-client-name.csv", "mediaType": mime},
                    ],
                }
            },
        },
    )
    assert response.status_code == 200 and "result" in response.json(), response.text
    with service_client_asgi_auth_context(headers):
        session_id = f"{flow_id}:{context_id}"
        assert await di.workflow_runtime.delete_state(session_id)
        restarted = DurableWorkflowRuntime(redis_client=di.redis_client)
        state = await restarted.get_state(session_id)
    assert state is not None
    attachment, = _state_files(state)
    return attachment


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_two_chats_reuse_catalog_document_and_honor_revocation(
    client, office_client, flow_id, mock_llm_with_queue, auth_headers_system,
    auth_headers_system_user2, system_user2_id, di, unique_id,
) -> None:
    owner, viewer = auth_headers_system, auth_headers_system_user2
    catalog_id = await create_private_catalog(office_client, owner, unique_id)
    members = [{"user_id": system_user2_id, "relation": "viewer"}]
    await patch_access_members(
        office_client, owner, resource_path=f"/documents/api/v1/catalogs/{catalog_id}/access", members=members,
    )
    data = f"Private draft {unique_id}".encode()
    file_id = await upload_txt_document(
        office_client, owner, title=f"brief-{unique_id}", content=data, catalog_id=catalog_id,
    )
    source = await FileRecord.get(file_id)
    assert source and source.catalog_id == catalog_id and source.download_url and not source.is_public
    refs: list[FileRef] = []
    sessions: list[str] = []
    for actor in (owner, viewer):
        mock_llm_with_queue([{"type": "text", "content": "Received"}])
        context_id = str(uuid.uuid4())
        sessions.append(f"{flow_id}:{context_id}")
        ref = await _link_in_chat(
            client, di, flow_id, actor, source.download_url, source.content_type, context_id=context_id,
        )
        assert ref.file_id == file_id and ref.url == source.download_url and ref.checksum == source.checksum
        refs.append(ref)
    with service_client_asgi_auth_context(owner):
        await _rehearse_session_retention(di, source, flow_id, sessions[0], data, unique_id)
    for session, actor, expected in zip(sessions, (owner, viewer), refs, strict=True):
        with service_client_asgi_auth_context(actor):
            runtime = DurableWorkflowRuntime(redis_client=di.redis_client)
            assert _state_files(await runtime.get_state(session)) == [expected]
        assert (await office_client.get(source.download_url, headers=actor)).content == data
    renamed = await office_client.patch(
        f"/documents/api/v1/documents/{file_id}", headers=owner,
        json={"title": f"approved-{unique_id}.txt"},
    )
    assert renamed.status_code == 200, renamed.text
    after = await FileRecord.get(file_id)
    assert after and after.catalog_id == catalog_id and after.s3_key == source.s3_key
    assert after.original_name != source.original_name and after.checksum == source.checksum
    target = await create_private_catalog(office_client, owner, unique_id, title_prefix="moved")
    acl = f"/documents/api/v1/catalogs/{target}/access"
    moved = await office_client.post(
        f"/documents/api/v1/documents/{file_id}/move", headers=owner, json={"catalog_id": target},
    )
    assert moved.status_code == 200 and moved.json()["catalog_id"] == target, moved.text
    relocated = await FileRecord.get(file_id)
    assert relocated and relocated.s3_key == source.s3_key and relocated.checksum == source.checksum
    assert refs[1].url
    denied = await office_client.get(refs[1].url, headers=viewer)
    assert denied.status_code in (403, 404) and data not in denied.content
    await patch_access_members(office_client, owner, resource_path=acl, members=members)
    for ref, actor in zip(refs, (owner, viewer), strict=True):
        assert ref.url
        opened = await office_client.get(ref.url, headers=actor)
        assert opened.status_code == 200 and opened.content == data
    revoked = await office_client.patch(acl, headers=owner, json={"members": []})
    assert revoked.status_code == 200, revoked.text
    assert refs[0].url and refs[1].url
    denied = await office_client.get(refs[1].url, headers=viewer)
    assert denied.status_code in (403, 404) and data not in denied.content
    assert (await office_client.get(refs[0].url, headers=owner)).content == data


async def _rehearse_session_retention(
    di, document: FileRecord, flow_id: str, session_id: str, content: bytes, unique_id: str,
) -> None:
    """Replay an incomplete metadata snapshot in a transaction and verify the database rollback."""
    from oxyde import atomic

    from core.config import get_settings
    from core.files.backfill import FileRetentionBackfillService
    from core.files.create_spec import FileSourceKind, FileSourceRef
    from core.files.object_store.gate import FileGate
    from core.files.object_store.principals import SystemPrincipal
    from core.files.registry import build_file_create_spec

    spec = build_file_create_spec(
        source_kind=FileSourceKind.FLOW_SESSION,
        source_ref=FileSourceRef(flow_id=flow_id, session_id=session_id, delivery_id=unique_id),
    )
    output = await di.files_service.create(
        spec, b"Transient result", original_name=f"{unique_id}.txt", content_type="text/plain",
    )
    assert output.expires_at and output.catalog_id
    ids = [document.file_id, output.file_id]
    service = FileRetentionBackfillService(get_settings().files)

    async def snapshot() -> dict[str, FileRecord]:
        return {key: await di.files_service.get(key) for key in ids}

    async def verify_bytes() -> None:
        for key, expected in zip(ids, (content, b"Transient result"), strict=True):
            handle = await FileGate().open(key, SystemPrincipal(document.company_id))
            assert await handle.read_bytes() == expected

    class Rollback(Exception):
        pass

    original = await snapshot()
    try:
        for key in ids:
            missing = {"expires_at": None}
            if key == document.file_id:
                missing["retention_kind"] = None
            assert await FileRecord.set(original[key].model_copy(update=missing))
        before = await snapshot()
        with pytest.raises(Rollback):
            async with atomic(using="shared"):
                assert (await service.backfill_batch(limit=2, file_ids=ids)).updated == 2
                restored = await snapshot()
                for key, record in restored.items():
                    assert record.model_dump(exclude={"updated_at"}) == original[key].model_dump(exclude={"updated_at"})
                await verify_bytes()
                assert (await service.backfill_batch(limit=2, file_ids=ids)).scanned == 0
                assert await snapshot() == restored
                raise Rollback
        assert await snapshot() == before
        await verify_bytes()
    finally:
        assert await FileRecord.set(original[document.file_id])
        _ = await di.files_service.delete(output.file_id)


class TestA2AFilesHandling:
    """Тесты обработки файлов в A2A сообщениях."""

    @pytest.mark.asyncio
    async def test_file_saved_and_in_state(self, client, flow_id, mock_llm_with_queue, sync_tools, di):
        """
        Проверяет что файл из Part.raw/url:
        1. Персистится (S3 + FileRecord), в state — file_id и url
        2. Запись в БД файлов находится по file_id
        """
        mock_llm_with_queue([{"type": "text", "content": "I received your file"}])

        test_content = b"Test file content for A2A"
        context_id = str(uuid.uuid4())

        resp = await client.post(
            f"/flows/api/v1/{flow_id}",
            headers=A2A_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": "test-file-1",
                "method": "SendMessage",
                "params": {
                    "message": _msg_with_file(
                        text="Process this file",
                        file_bytes=test_content,
                        file_name="document.txt",
                        mime_type="text/plain",
                        context_id=context_id,
                    )
                },
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert "result" in data, f"Expected result, got: {data}"

        workflow_runtime = di.workflow_runtime
        session_id = f"{flow_id}:{context_id}"
        state = await workflow_runtime.get_state(session_id)

        assert state is not None, "State should exist after message"
        files = _state_files(state)
        assert len(files) > 0, "State should have at least one file"

        file_info = files[0]
        assert file_info.original_name == "document.txt"
        assert file_info.content_type == "text/plain"
        assert file_info.file_size == len(test_content)
        assert file_info.file_id is not None
        assert file_info.url is not None
        assert "/api/v1/files/download/" in file_info.url
        assert file_info.url.startswith("/")
        stored = await di.files_service.get(file_info.file_id)
        assert stored is not None
        assert stored.file_size == len(test_content)

    @pytest.mark.asyncio
    async def test_file_with_uri_reuses_existing_file_record(
        self,
        client,
        frontend_client,
        flow_id,
        mock_llm_with_queue,
        sync_tools,
        auth_headers_system,
        di,
    ):
        """Part.url из chat upload остаётся тем же FileRecord, без повторной записи bytes."""
        mock_llm_with_queue([{"type": "text", "content": "I received your linked file"}])

        upload = await chunked_upload_file(
            frontend_client,
            auth_headers_system,
            content=b"a,b\n1,2\n",
            original_name="linked.csv",
            content_type="text/csv",
            spec_json=platform_auxiliary_upload_spec_json(is_public=False),
        )
        assert upload.status_code == 200, upload.text
        uploaded = upload.json()
        file_id = uploaded["file_id"]
        uri = uploaded["url"]
        file_info = await _link_in_chat(client, di, flow_id, auth_headers_system, uri, "text/csv")
        assert file_info.file_id == file_id
        assert file_info.original_name == "linked.csv"
        assert file_info.url == uri
        assert file_info.content_type == "text/csv"
        assert file_info.file_size == len(b"a,b\n1,2\n")

    @pytest.mark.asyncio
    async def test_file_info_in_content(self, client, flow_id, mock_llm_with_queue, sync_tools, di):
        """
        Проверяет что информация о файле добавляется в content сообщения.
        Агент должен видеть [FILE]...[/FILE] теги.
        """
        mock_llm_with_queue([{"type": "text", "content": "File received"}])

        test_content = b"Image data here"
        context_id = str(uuid.uuid4())

        resp = await client.post(
            f"/flows/api/v1/{flow_id}",
            headers=A2A_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": "test-file-2",
                "method": "SendMessage",
                "params": {
                    "message": _msg_with_image(
                        text="Analyze this image",
                        image_bytes=test_content,
                        file_name="screenshot.png",
                        context_id=context_id,
                    )
                },
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert "result" in data, f"Expected result, got: {data}"

        workflow_runtime = di.workflow_runtime
        session_id = f"{flow_id}:{context_id}"
        state = await workflow_runtime.get_state(session_id)

        assert state is not None
        content = state.get("content", "")

        assert "[FILE]" in content, f"Content should have [FILE] tag, got: {content}"
        assert "[/FILE]" in content, f"Content should have [/FILE] tag, got: {content}"
        assert "screenshot.png" in content, f"Content should have filename, got: {content}"
        assert "image/png" in content, f"Content should have content_type, got: {content}"
        assert "/api/v1/files/download/" in content

    @pytest.mark.asyncio
    async def test_multiple_files(self, client, flow_id, mock_llm_with_queue, sync_tools, di):
        """Проверяет обработку нескольких файлов в одном сообщении."""
        mock_llm_with_queue([{"type": "text", "content": "Multiple files received"}])

        context_id = str(uuid.uuid4())
        file1_content = b"First file content"
        file2_content = b"Second file content"

        message = {
            "messageId": str(uuid.uuid4()),
            "role": "ROLE_USER",
            "contextId": context_id,
            "parts": [
                {"text": "Process these files"},
                {
                    "raw": base64.b64encode(file1_content).decode("utf-8"),
                    "filename": "file1.txt",
                    "mediaType": "text/plain",
                },
                {
                    "raw": base64.b64encode(file2_content).decode("utf-8"),
                    "filename": "file2.txt",
                    "mediaType": "text/plain",
                },
            ],
        }

        resp = await client.post(
            f"/flows/api/v1/{flow_id}",
            headers=A2A_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": "test-file-3",
                "method": "SendMessage",
                "params": {"message": message},
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert "result" in data

        workflow_runtime = di.workflow_runtime
        session_id = f"{flow_id}:{context_id}"
        state = await workflow_runtime.get_state(session_id)

        assert state is not None
        files = _state_files(state)
        assert len(files) == 2, f"Should have 2 files, got: {files}"

        file_names = [f.original_name for f in files]
        assert "file1.txt" in file_names
        assert "file2.txt" in file_names
        for file_info in files:
            assert file_info.file_id is not None, "Each persisted file should have file_id"

        content = state.get("content", "")
        assert content.count("[FILE]") == 2, "Content should have 2 [FILE] tags"

    @pytest.mark.asyncio
    async def test_message_without_files(self, client, flow_id, mock_llm_with_queue, sync_tools, di):
        """Проверяет что сообщение без файлов работает как раньше."""
        mock_llm_with_queue([{"type": "text", "content": "Simple response"}])

        context_id = str(uuid.uuid4())

        resp = await client.post(
            f"/flows/api/v1/{flow_id}",
            headers=A2A_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": "test-no-file",
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": str(uuid.uuid4()),
                        "role": "ROLE_USER",
                        "contextId": context_id,
                        "parts": [{"text": "Hello without files"}],
                    }
                },
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert "result" in data

        workflow_runtime = di.workflow_runtime
        session_id = f"{flow_id}:{context_id}"
        state = await workflow_runtime.get_state(session_id)

        assert state is not None
        assert _state_files(state) == [], "Files should be empty list"
        assert "[FILE]" not in state.get("content", "")


class TestIncomingA2aFilesUnit:
    """Unit-тесты извлечения и форматирования A2A-вложений без диска."""

    def test_extract_incoming_bytes_in_memory(self):
        """Part.raw декодируется в память, без записи файла."""
        from a2a.types import Message, Part
        from a2a.types.a2a_pb2 import ROLE_USER

        from apps.flows.src.files.handler import extract_incoming_a2a_files

        file_content = b"Test binary content"
        message = Message(
            message_id=str(uuid.uuid4()),
            role=ROLE_USER,
            parts=[
                Part(text="Hello"),
                Part(
                    raw=file_content,
                    filename="test.bin",
                    media_type="application/octet-stream",
                ),
            ],
        )

        incoming = extract_incoming_a2a_files(message)

        assert len(incoming) == 1
        one = incoming[0]
        assert one.original_name == "test.bin"
        assert one.content_type == "application/octet-stream"
        assert one.file_size == len(file_content)
        assert one.data == file_content
        assert one.uri is None

    def test_format_a2a_files_content(self):
        """Форматирование записей state.files в текст для агента."""
        from core.files.file_ref import format_a2a_files_content

        files_data = [
            FileRef(
                original_name="doc.pdf",
                url="/frontend/api/v1/files/download/file_abc",
                content_type="application/pdf",
                file_size=1024,
                file_id="file_abc",
            ),
            FileRef(
                original_name="ref.png",
                url="https://cdn.example.com/ref.png",
                content_type="image/png",
                file_size=0,
            ),
        ]

        formatted = format_a2a_files_content(files_data)

        assert "[FILE]" in formatted
        assert "[/FILE]" in formatted
        assert "doc.pdf" in formatted
        assert "ref.png" in formatted
        assert "/frontend/api/v1/files/download/file_abc" in formatted
        assert "https://cdn.example.com/ref.png" in formatted
        assert "application/pdf" in formatted
        assert "image/png" in formatted
