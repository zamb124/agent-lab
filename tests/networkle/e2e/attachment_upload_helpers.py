"""NETWORKLE e2e: chunked Files upload + attach by file_id."""

from __future__ import annotations

from typing import cast

import pymupdf
from httpx2 import AsyncClient, Response

from core.files.create_spec import (
    FileCreateSpec,
    FilePostCreate,
    FileSourceKind,
    FileSourceRef,
)
from core.files.registry import default_retention_for_source
from core.types import require_json_object
from tests.files.chunked_upload_helpers import chunked_upload_file
from tests.networkle.e2e._json_helpers import object_str

NETWORKLE_FILES_API_PREFIX = "/networkle/api/v1/files"


def text_pdf_bytes(text: str) -> bytes:
    with pymupdf.open() as document:
        page = document.new_page()
        _ = page.insert_text((72, 72), text)
        return document.tobytes()


def networkle_entity_upload_spec_json(
    *,
    entity_id: str,
    entity_type: str,
    entity_title: str,
) -> str:
    spec = FileCreateSpec(
        source_kind=FileSourceKind.NETWORKLE_ENTITY,
        source_ref=FileSourceRef(
            entity_id=entity_id,
            entity_type=entity_type,
            entity_title=entity_title,
        ),
        retention=default_retention_for_source(FileSourceKind.NETWORKLE_ENTITY),
        post_create=FilePostCreate(is_public=False),
    )
    return spec.model_dump_json()


async def upload_and_attach_networkle_file(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    entity_id: str,
    entity_type: str,
    entity_title: str,
    filename: str,
    content: bytes,
    content_type: str = "application/octet-stream",
) -> Response:
    uploaded = await chunked_upload_file(
        networkle_client,
        headers,
        content=content,
        original_name=filename,
        content_type=content_type,
        spec_json=networkle_entity_upload_spec_json(
            entity_id=entity_id,
            entity_type=entity_type,
            entity_title=entity_title,
        ),
        files_api_prefix=NETWORKLE_FILES_API_PREFIX,
    )
    if uploaded.status_code != 200:
        raise AssertionError(
            f"NETWORKLE chunked upload failed: {uploaded.status_code} {uploaded.text}"
        )
    upload_body = require_json_object(cast(object, uploaded.json()), "chunked complete")
    file_id = object_str(upload_body.get("file_id"), field="file_id")
    return await networkle_client.post(
        f"/networkle/api/v1/entities/{entity_id}/attachments",
        headers=headers,
        json={"file_id": file_id},
    )
