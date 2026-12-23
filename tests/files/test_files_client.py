"""
FilesClient — HTTP-обёртка над /{segment}/api/v1/files/* целевого сервиса.
"""

from __future__ import annotations

import pytest

from core.clients.files_client import FilesClient
from core.clients.service_client import ServiceClient
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.urls import files_api_target, files_download_url
from tests.files.chunked_upload_helpers import platform_auxiliary_spec
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.s3 import require_s3_configured


@pytest.mark.parametrize("service", ["inference", "/router/"])
def test_private_model_services_do_not_expose_files(service: str) -> None:
    with pytest.raises(ValueError, match="does not expose"):
        FilesClient(ServiceClient(), service=service)
    with pytest.raises(ValueError, match="does not expose"):
        files_download_url("f", route_segment=service)


@pytest.mark.parametrize(("name", "service", "segment"), [
    ("office", "office", "documents"), ("documents", "office", "documents"),
    ("rag_worker", "rag", "rag"), ("flows_worker", "flows", "flows"), ("voice", "voice", "voice"),
])
def test_files_http_target_and_public_url_match(name: str, service: str, segment: str) -> None:
    target, prefix = files_api_target(name)
    assert (target, prefix) == (service, f"/{segment}/api/v1/files")
    assert files_download_url("f", route_segment=name) == f"{prefix}/download/f"


@pytest.mark.asyncio
async def test_files_client_create_via_frontend(frontend_client, auth_headers_system, unique_id: str):
    require_s3_configured()
    payload = f"client-{unique_id}".encode("utf-8")

    client = FilesClient(ServiceClient(), service="frontend")
    with service_client_asgi_auth_context(auth_headers_system):
        response = await client.create(
            platform_auxiliary_spec(),
            payload,
            original_name=f"client-{unique_id}.txt",
            content_type="text/plain",
        )
    assert response.file_id
    assert response.url and response.url.startswith("/frontend/api/v1/files/download/")

    download = await frontend_client.get(
        f"/frontend/api/v1/files/download/{response.file_id}",
        headers=auth_headers_system,
    )
    assert download.status_code == 200
    assert download.content == payload


@pytest.mark.asyncio
async def test_files_client_register_s3(
    frontend_client,
    auth_headers_system,
    s3_client,
    unique_id: str,
):
    from core.config import get_settings

    settings = get_settings()
    if settings.s3.bucket_name == "":
        pytest.fail("S3 bucket_name is required")

    s3_key = f"test/files-client/{unique_id}.bin"
    payload = b"files client register"
    _ = await s3_client.upload_bytes(payload, s3_key, content_type="application/octet-stream")

    client = FilesClient(ServiceClient(), service="frontend")
    with service_client_asgi_auth_context(auth_headers_system):
        response = await client.register_s3(
            platform_auxiliary_spec(),
            s3_key=s3_key,
            storage_id=PLATFORM_STORAGE_ID,
            original_name=f"{unique_id}.bin",
            content_type="application/octet-stream",
            file_size=len(payload),
        )
    assert response.file_id
    assert response.url and response.url.startswith("/frontend/api/v1/files/download/")
    meta = await frontend_client.get(
        f"/frontend/api/v1/files/{response.file_id}",
        headers=auth_headers_system,
    )
    assert meta.status_code == 200
    assert meta.json()["file_size"] == len(payload)
