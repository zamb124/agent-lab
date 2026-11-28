"""Размещение файла и каталогов одной транзакцией."""

from __future__ import annotations

import pytest

from core.documents.catalog import DocumentCatalog
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord
from core.files.object_storage import PLATFORM_STORAGE_ID


def _record(file_id: str, name: str) -> FileRecord:
    return FileRecord(
        file_id=file_id,
        original_name=name,
        s3_key=f"place/{file_id}",
        storage_id=PLATFORM_STORAGE_ID,
        content_type="text/plain",
        file_size=4,
        uploaded_by="owner",
        checksum="abc",
    )


async def test_place_record_creates_path_and_renames_on_second_file(unique_id: str) -> None:
    """Два сегмента создают два каталога. Занятое имя при fail не плодит файл, autorename добавляет второй."""
    company_id = f"docs-{unique_id}"
    namespace = f"ns-{unique_id}"
    first_id = f"file-a-{unique_id}"
    second_id = f"file-b-{unique_id}"
    third_id = f"file-c-{unique_id}"
    try:
        placed, created = await DocumentCatalog.place_record(
            _record(first_id, "note.txt"),
            company_id=company_id,
            namespace=namespace,
            user_id=f"user-{unique_id}",
            segments=["Folder", "Child"],
            managed=False,
            conflict="fail",
            dedupe_identical=False,
            start_catalog_id=None,
            source_kind=FileSourceKind.OFFICE_DOCUMENT,
            anchor_index=None,
            anchor_source_object=None,
            anchor_company_visible=False,
        )
        assert [catalog.title for catalog in created] == ["Folder", "Child"]
        assert placed.original_name == "note.txt"
        assert placed.catalog_id == created[1].catalog_id
        assert placed.company_id == company_id
        with pytest.raises(PlatformConflictError, match="name already exists: note.txt"):
            _ = await DocumentCatalog.place_record(
                _record(second_id, "note.txt"),
                company_id=company_id,
                namespace=namespace,
                user_id=f"user-{unique_id}",
                segments=["Folder", "Child"],
                managed=False,
                conflict="fail",
                dedupe_identical=False,
                start_catalog_id=None,
                source_kind=FileSourceKind.OFFICE_DOCUMENT,
                anchor_index=None,
                anchor_source_object=None,
                anchor_company_visible=False,
            )
        assert await FileRecord.get(second_id) is None
        renamed, renamed_created = await DocumentCatalog.place_record(
            _record(third_id, "note.txt"),
            company_id=company_id,
            namespace=namespace,
            user_id=f"user-{unique_id}",
            segments=["Folder", "Child"],
            managed=False,
            conflict="autorename",
            dedupe_identical=False,
            start_catalog_id=None,
            source_kind=FileSourceKind.OFFICE_DOCUMENT,
            anchor_index=None,
            anchor_source_object=None,
            anchor_company_visible=False,
        )
        assert renamed_created == []
        assert renamed.original_name == "note (1).txt"
        assert renamed.catalog_id == placed.catalog_id
        with pytest.raises(PlatformNotFoundError, match="catalog not found"):
            _ = await DocumentCatalog.place_record(
                _record(f"missing-{unique_id}", "note.txt"),
                company_id=company_id,
                namespace=namespace,
                user_id=f"user-{unique_id}",
                segments=["Child"],
                managed=False,
                conflict="fail",
                dedupe_identical=False,
                start_catalog_id=f"absent-{unique_id}",
                source_kind=FileSourceKind.OFFICE_DOCUMENT,
                anchor_index=None,
                anchor_source_object=None,
                anchor_company_visible=False,
            )
    finally:
        _ = await FileRecord.objects.filter(company_id=company_id).delete()
        _ = await DocumentCatalog.objects.filter(
            company_id=company_id, namespace=namespace
        ).delete()
