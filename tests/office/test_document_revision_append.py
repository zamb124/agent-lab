"""Ревизии документа."""

from __future__ import annotations

import pytest

from apps.office.models.revision import OfficeDocumentRevision
from core.errors.boundary import PlatformConflictError
from core.files.models import FileRecord
from tests.office.access_helpers import (
    create_private_catalog,
    patch_access_members,
    upload_txt_document,
)


@pytest.mark.asyncio
async def test_append_numbers_revisions_for_one_file(
    office_di,
    unique_id: str,
) -> None:
    _ = office_di
    file_id = f"file-{unique_id}"
    first = await OfficeDocumentRevision.append(
        file_id=file_id,
        revision_file_id=f"snap-1-{unique_id}",
        created_by_user_id="user-1",
    )
    second = await OfficeDocumentRevision.append(
        file_id=file_id,
        revision_file_id=f"snap-2-{unique_id}",
        created_by_user_id="user-1",
    )
    assert first.revision_number == 1
    assert second.revision_number == 2
    listed = await OfficeDocumentRevision.list_by_revision_number_desc(file_id, limit=10)
    assert [row.revision_number for row in listed] == [2, 1]


@pytest.mark.asyncio
async def test_revisions_keep_bytes_and_follow_document_access(
    office_client, frontend_client, frontend_di, auth_headers_system, auth_headers_system_user2, system_user2_id, unique_id,
):
    owner, viewer = auth_headers_system, auth_headers_system_user2
    catalog = await create_private_catalog(office_client, owner, unique_id)
    first = b"Monthly payment 2450"
    second = b"Monthly payment 3100"
    fid = await upload_txt_document(office_client, owner, catalog_id=catalog, title=f"terms-{unique_id}", content=first)
    path = f"/documents/api/v1/documents/{fid}"
    history = f"{path}/revisions"
    files = frontend_di.files_service
    await patch_access_members(
        office_client, owner, resource_path=f"{path}/access", members=[{"user_id": system_user2_id, "relation": "viewer"}],
    )
    denied = await office_client.post(history, headers=viewer)
    assert denied.status_code == 403, denied.text

    async def capture():
        response = await office_client.post(history, headers=owner)
        assert response.status_code == 200, response.text
        snapshot = await files.get(response.json()["revision_file_id"])
        assert snapshot.file_id != fid and not snapshot.is_public and snapshot.catalog_id is None
        return snapshot

    original = await capture()
    record = await files.get(fid)
    replaced = await files.replace_content(record, second, content_type="text/plain", expected_checksum=record.checksum)
    updated = await capture()
    assert record.checksum == original.checksum != updated.checksum == replaced.checksum
    assert original.file_id != updated.file_id
    rebound = await office_client.post(
        "/documents/api/v1/documents", headers=owner,
        json={"file_id": original.file_id, "title": "Copy", "catalog_id": catalog},
    )
    assert rebound.status_code == 403, rebound.text
    with pytest.raises(PlatformConflictError):
        await files.replace_content(original, second, content_type="text/plain", expected_checksum=original.checksum)
    listing = await office_client.get(history, headers=viewer)
    assert listing.status_code == 200, listing.text
    assert [item["revision_file_id"] for item in listing.json()["items"]] == [updated.file_id, original.file_id]
    urls = [f"/documents/api/v1/files/download/{item.file_id}" for item in (original, updated)]
    for url, data in zip(urls, (first, second), strict=True):
        download = await office_client.get(url, headers=viewer)
        assert download.status_code == 200 and download.content == data, download.text
    await patch_access_members(office_client, owner, resource_path=f"{path}/access", members=[])
    for url in [history, *urls]:
        response = await office_client.get(url, headers=viewer)
        assert response.status_code in (403, 404), response.text
    assert (await office_client.delete(path, headers=owner)).status_code == 204
    assert (await office_client.get(urls[0], headers=owner)).status_code in (403, 404)
    removed = await office_client.delete(f"{path}/permanent", headers=owner)
    assert removed.status_code == 204, removed.text
    assert not await FileRecord.get_many([fid, original.file_id, updated.file_id])
    assert not await OfficeDocumentRevision.list_by_revision_number_desc(fid, limit=10)
