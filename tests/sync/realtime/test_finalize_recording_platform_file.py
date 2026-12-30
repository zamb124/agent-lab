"""Регистрация записи встречи в FileRepository: GET .../files/download/{id} не 404."""

from __future__ import annotations

import uuid

import pytest
from httpx2 import ASGITransport, AsyncClient

from apps.sync.realtime.tasks import (
    _register_platform_file_record_for_call_recording,
)
from apps.sync.services.recording_service import recording_object_key
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.config import get_settings
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.object_store.s3_client import S3Client


@pytest.mark.asyncio
async def test_call_recording_register_platform_file_then_download_ok(
    frontend_app,
    s3_client: S3Client,
    unique_id: str,
    company_id: str,
    sync_user_id: str,
    sync_auth_headers: dict[str, str],
    sync_user2_id: str,
    sync_auth_headers_user2: dict[str, str],
) -> None:
    call_id = uuid.uuid4().hex
    recording_id = uuid.uuid4().hex
    s3_key = recording_object_key(
        company_id=company_id,
        call_id=call_id,
        recording_id=recording_id,
    )
    payload = b"sync-test-recording-bytes"
    channel_id = f"ch-{unique_id}"
    access = SyncChannelAccessService(frontend_app.state.di.authz_service)
    await access.set_member(channel_id, user_id=sync_user_id, relation="member")

    try:
        assert await s3_client.upload_bytes(payload, s3_key, content_type="video/mp4")
        file_size = await _register_platform_file_record_for_call_recording(
            files_service=frontend_app.state.di.files_service,
            raw_file_id=recording_id,
            company_id=company_id,
            channel_id=channel_id,
            call_id=call_id,
            recording_id=recording_id,
            started_by_user_id=sync_user_id,
            raw_original_name=f"{recording_id}.mp4",
            storage_id=PLATFORM_STORAGE_ID,
            s3=get_settings().s3,
        )
        assert file_size == len(payload)

        transport = ASGITransport(app=frontend_app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as http:
            url = f"/frontend/api/v1/files/download/{recording_id}"
            dl = await http.get(url, headers=sync_auth_headers)
            assert dl.status_code == 200 and dl.content == payload

            async def denied() -> None:
                blocked = await http.get(url, headers=sync_auth_headers_user2)
                assert blocked.status_code in {403, 404}
                assert payload not in blocked.content and s3_key not in blocked.text
                assert "location" not in blocked.headers

            await denied()
            await access.set_member(channel_id, user_id=sync_user2_id, relation="member")
            invited = await http.get(url, headers=sync_auth_headers_user2)
            assert invited.status_code == 200 and invited.content == payload
            await access.remove_member(channel_id, user_id=sync_user2_id)
            await denied()
            assert (await http.get(url, headers=sync_auth_headers)).content == payload
    finally:
        await access.sync_channel_deleted(channel_id)
        await s3_client.delete_file(s3_key)
        from core.files.models import FileRecord

        _ = await FileRecord.delete_by_id(recording_id)
