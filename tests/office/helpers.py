"""Helpers для Office-тестов: chunked Files API на office + bind document."""

from __future__ import annotations

from httpx2 import AsyncClient, Response

from apps.office.services.catalog_rag_index_service import OFFICE_CATALOG_RAG_NAMESPACE_PREFIX
from core.documents.placement import DocumentPlacement
from core.files.create_spec import (
    FileCreateSpec,
    FilePostCreate,
    FileSourceKind,
    FileSourceRef,
)
from core.files.registry import default_retention_for_source
from tests.files.chunked_upload_helpers import chunked_upload_file

OFFICE_FILES_API_PREFIX = "/documents/api/v1/files"


def office_document_upload_spec_json(*, namespace: str = "default") -> str:
    spec = FileCreateSpec(
        source_kind=FileSourceKind.OFFICE_DOCUMENT,
        source_ref=FileSourceRef(entity_id=namespace),
        retention=default_retention_for_source(FileSourceKind.OFFICE_DOCUMENT),
        placement=DocumentPlacement(catalog_path=["Documents"]),
        post_create=FilePostCreate(is_public=False),
    )
    return spec.model_dump_json()


async def upload_office_file_bytes(
    office_client: AsyncClient,
    headers: dict[str, str],
    *,
    filename: str,
    content: bytes,
    content_type: str = "application/octet-stream",
    namespace: str = "default",
) -> dict[str, object]:
    upload_response = await chunked_upload_file(
        office_client,
        headers,
        content=content,
        original_name=filename,
        content_type=content_type,
        spec_json=office_document_upload_spec_json(namespace=namespace),
        files_api_prefix=OFFICE_FILES_API_PREFIX,
    )
    if upload_response.status_code != 200:
        raise AssertionError(
            f"Office file upload failed: {upload_response.status_code} {upload_response.text}"
        )
    payload = upload_response.json()
    if not isinstance(payload, dict):
        raise TypeError("upload response must be JSON object")
    return payload


def catalog_rag_namespace_id(catalog_id: str) -> str:
    return f"{OFFICE_CATALOG_RAG_NAMESPACE_PREFIX}{catalog_id}"


async def enable_catalog_rag_index(office_client, catalog_id: str, headers: dict[str, str]) -> dict[str, object]:
    response = await office_client.post(
        f"/documents/api/v1/catalogs/{catalog_id}/rag-index/enable",
        headers=headers,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["rag_namespace_id"] == catalog_rag_namespace_id(catalog_id)
    return payload


async def export_bytes(
    client: AsyncClient,
    headers: dict[str, str],
    file_id: str,
    table_name: str,
    *,
    source_format: str,
) -> tuple[Response, bytes]:
    """Экспорт отдаёт ephemeral FileRecord; байты — по его `download_url` через Files API."""
    exported = await client.get(
        f"/documents/api/v1/data-tables/{file_id}/tables/{table_name}/export",
        headers=headers,
        params={"source_format": source_format},
    )
    assert exported.status_code == 200, exported.text
    record = exported.json()
    assert record["original_name"] == f"{table_name}.{source_format}"
    download_url = record["download_url"]
    assert isinstance(download_url, str) and download_url
    downloaded = await client.get(download_url, headers=headers)
    assert downloaded.status_code == 200, downloaded.text
    return downloaded, downloaded.content
