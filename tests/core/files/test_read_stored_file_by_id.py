"""Чтение файла по id не требует процессного синглтона хранилища."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.frontend.di import FrontendDi
from core.files.models import FileRecord, FileStatus
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.reader.exceptions import FileReadError, StoredFileNotFound
from core.files.reader.service import read_stored_file_by_id


def _record(
    *,
    file_id: str,
    company_id: str | None,
    storage_id: str,
    s3_key: str,
    storage_url: str | None,
) -> FileRecord:
    return FileRecord(
        file_id=file_id,
        original_name=f"{file_id}.txt",
        name_key=f"{file_id}.txt",
        s3_key=s3_key,
        storage_id=storage_id,
        storage_url=storage_url,
        content_type="text/plain",
        file_size=1,
        status=FileStatus.READY,
        company_id=company_id,
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


@pytest.mark.asyncio
async def test_missing_file_raises_not_found(frontend_di: FrontendDi, unique_id: str) -> None:
    _ = frontend_di
    missing = f"file_missing_{unique_id}"
    with pytest.raises(StoredFileNotFound, match=f"File not found in storage: {missing}"):
        _ = await read_stored_file_by_id(missing)
    with pytest.raises(FileReadError, match="File not found in storage:    "):
        _ = await read_stored_file_by_id("   ")


@pytest.mark.asyncio
async def test_missing_object_is_distinct_from_storage_failure(frontend_di: FrontendDi, unique_id: str) -> None:
    _ = frontend_di
    file_id = f"file_missing_object_{unique_id}"
    _ = await FileRecord.set(_record(
        file_id=file_id, company_id="system", storage_id=PLATFORM_STORAGE_ID,
        s3_key=f"files/{file_id}", storage_url=None,
    ))
    try:
        with pytest.raises(StoredFileNotFound, match="object is missing"):
            _ = await read_stored_file_by_id(file_id)
        assert await FileRecord.get(file_id) is not None
    finally:
        _ = await FileRecord.delete_by_id(file_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("company_id", [None, ""])
async def test_stored_object_without_company_raises(
    frontend_di: FrontendDi,
    unique_id: str,
    company_id: str | None,
) -> None:
    _ = frontend_di
    file_id = f"file_nocompany_{unique_id}_{company_id}"
    _ = await FileRecord.set(
        _record(
            file_id=file_id,
            company_id=company_id,
            storage_id="platform",
            s3_key=f"files/{file_id}",
            storage_url=None,
        )
    )
    try:
        with pytest.raises(FileReadError, match=f"File has no company: {file_id}"):
            _ = await read_stored_file_by_id(file_id)
        assert await FileRecord.get(file_id) is not None
    finally:
        _ = await FileRecord.delete_by_id(file_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("storage_url", "label"),
    [
        (None, "none"),
        ("", "empty"),
        ("ftp://files.example/note.txt", "ftp"),
        ("not-a-url", "bare"),
    ],
)
async def test_record_without_object_or_http_source_raises(
    frontend_di: FrontendDi,
    unique_id: str,
    storage_url: str | None,
    label: str,
) -> None:
    _ = frontend_di
    file_id = f"file_nosource_{unique_id}_{label}"
    _ = await FileRecord.set(
        _record(
            file_id=file_id,
            company_id=f"co_{unique_id}",
            storage_id="",
            s3_key="",
            storage_url=storage_url,
        )
    )
    try:
        with pytest.raises(FileReadError, match=f"File source is not configured: {file_id}"):
            _ = await read_stored_file_by_id(file_id)
    finally:
        _ = await FileRecord.delete_by_id(file_id)


@pytest.mark.asyncio
async def test_http_source_is_fetched_and_not_treated_as_unconfigured(
    frontend_di: FrontendDi,
    unique_id: str,
) -> None:
    _ = frontend_di
    file_id = f"file_http_{unique_id}"
    _ = await FileRecord.set(
        _record(
            file_id=file_id,
            company_id=f"co_{unique_id}",
            storage_id="",
            s3_key="",
            storage_url="http://127.0.0.1:9/missing-file",
        )
    )
    try:
        with pytest.raises(Exception) as caught:
            _ = await read_stored_file_by_id(file_id)
        assert not isinstance(caught.value, FileReadError)
        assert await FileRecord.get(file_id) is not None
    finally:
        _ = await FileRecord.delete_by_id(file_id)
