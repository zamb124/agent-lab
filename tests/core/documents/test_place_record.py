"""Размещение файла и каталогов одной транзакцией."""

from __future__ import annotations

import asyncio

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
        source_kind=FileSourceKind.OFFICE_DOCUMENT.value,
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


async def test_recurring_report_names_preserve_files_and_reuse_gaps(unique_id: str) -> None:
    """After more than one batch of reports, concurrent saves must get distinct names."""
    company = f"reports-{unique_id}"
    name = "Продажи.xlsx"
    folder, _ = await DocumentCatalog.ensure_child(
        company_id=company, namespace=company, parent_catalog_id=None, title="Отчёты", owner_user_id="owner",
    )

    async def place(index: int, *, dedupe: bool = False) -> FileRecord:
        return await DocumentCatalog.assign_file(
            _record(f"{unique_id}-{index}", name),
            company_id=company,
            namespace=company,
            catalog_id=folder.catalog_id,
            original_name=name,
            conflict="autorename",
            dedupe_identical=dedupe,
        )

    try:
        for index in range(65):
            saved = await place(index)
            assert saved.original_name == (name if index == 0 else f"Продажи ({index}).xlsx")
        pair = await asyncio.gather(place(65), place(66))
        assert {item.original_name for item in pair} == {"Продажи (65).xlsx", "Продажи (66).xlsx"}
        assert await FileRecord.count_in_catalog(folder.catalog_id) == 67
        assert (await place(67, dedupe=True)).file_id == f"{unique_id}-0"
        _ = await FileRecord.objects.filter(file_id=f"{unique_id}-3").delete()
        moved = await place(66)
        assert moved.original_name == "Продажи (3).xlsx"
        assert (await place(66)).original_name == moved.original_name
        assert await FileRecord.count_in_catalog(folder.catalog_id) == 66
    finally:
        _ = await FileRecord.objects.filter(company_id=company).delete()
        _ = await DocumentCatalog.objects.filter(company_id=company).delete()


async def test_same_bytes_preserve_provenance_and_visibility(unique_id: str) -> None:
    company = f"docs-{unique_id}"
    folder, _ = await DocumentCatalog.ensure_child(
        company_id=company, namespace=company, parent_catalog_id=None, title="Files", owner_user_id="owner"
    )

    async def place(index: int, source: str, *, public: bool = False) -> FileRecord:
        record = _record(f"{unique_id}-{index}", "report.txt")
        record.metadata = {"inputs": [{"file_id": source, "checksum": "a"}]}
        record.is_public = public
        return await DocumentCatalog.assign_file(
            record, company_id=company, namespace=company, catalog_id=folder.catalog_id,
            original_name=record.original_name, conflict="autorename", dedupe_identical=True,
        )

    try:
        first = await place(0, "one")
        repeat = await place(1, "one")
        second = await place(2, "two")
        shared = await place(3, "one", public=True)
        assert first.file_id == repeat.file_id
        assert len({first.file_id, second.file_id, shared.file_id}) == 3
        assert second.metadata["inputs"] == [{"file_id": "two", "checksum": "a"}]
        assert shared.is_public and not first.is_public
    finally:
        _ = await FileRecord.objects.filter(catalog_id=folder.catalog_id).delete()
        _ = await DocumentCatalog.objects.filter(catalog_id=folder.catalog_id).delete()


@pytest.mark.parametrize("nested", [False, True])
async def test_concurrent_catalog_creation_keeps_source_identity(unique_id: str, nested: bool) -> None:
    company = f"docs-{unique_id}"
    parent = None
    if nested:
        root, _ = await DocumentCatalog.ensure_child(
            company_id=company, namespace=company, parent_catalog_id=None, title="Flows", owner_user_id="owner",
        )
        parent = root.catalog_id

    async def ensure(title: str, source: str) -> tuple[DocumentCatalog, bool]:
        return await DocumentCatalog.ensure_child(
            company_id=company, namespace=company, parent_catalog_id=parent, title=title,
            owner_user_id="owner", managed=True, source_object=source,
        )

    source = f"flow:{company}/first"
    try:
        results = await asyncio.gather(*(ensure("Reports", source) for _ in range(6)))
        assert sum(created for _, created in results) == 1
        assert len({row.catalog_id for row, _ in results}) == 1
        assert all(row.source_object == source and row.parent_catalog_id == parent for row, _ in results)
        with pytest.raises(PlatformConflictError):
            _ = await ensure("Reports", f"flow:{company}/second")
        with pytest.raises(PlatformConflictError):
            _ = await ensure("Other", source)
    finally:
        _ = await DocumentCatalog.objects.filter(company_id=company).delete()
