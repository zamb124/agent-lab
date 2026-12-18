from __future__ import annotations

import pytest

from core.files.create_spec import FileSourceKind
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_for_record
from core.files.registry import default_retention_for_source
from core.files.storage import FileStorage, retention_fields_from_spec
from core.types import JsonObject


@pytest.mark.asyncio
async def test_process_file_from_bytes_encodes_unicode_metadata_for_s3() -> None:
    storage = FileStorage()
    retention = default_retention_for_source(FileSourceKind.GENERATED_EPHEMERAL)
    retention_kind, ttl_seconds = retention_fields_from_spec(retention)
    metadata: JsonObject = {"query": "лучшие статьи о кошках"}
    record = await storage.upload_bytes(
        data=b"<html></html>",
        original_name="snapshot.html",
        content_type="text/html",
        uploaded_by=None,
        company_id="system",
        is_public=False,
        retention_kind=retention_kind,
        ttl_seconds=ttl_seconds,
        metadata=metadata,
        source_kind=FileSourceKind.GENERATED_EPHEMERAL,
    )

    try:
        saved = await storage.get(record.file_id)
        assert saved is not None
        assert saved.metadata == metadata
        client = await client_for(await resolve_for_record(saved))
        head = await client.get_object_metadata(saved.s3_key)
        assert head.metadata == {"source_kind": FileSourceKind.GENERATED_EPHEMERAL.value}
    finally:
        await storage.delete(record.file_id)
