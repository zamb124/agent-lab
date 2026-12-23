"""
Интеграционные тесты S3 клиента.
Работают с реальным S3 хранилищем и БД.
"""

from pathlib import Path
from urllib.parse import urlparse

import pytest

from core.config import get_settings
from core.files.models import FileRecord, FileStatus
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.object_store.s3_client import S3ClientFactory


class TestS3Integration:
    async def test_s3_client_creation_from_config(self, s3_client):
        s3 = get_settings().s3
        assert s3_client.bucket_name == s3.bucket_name
        assert s3_client.require_bucket_config_key() == PLATFORM_STORAGE_ID
        assert s3_client.provider_name == s3.provider
        assert s3_client.endpoint_url == s3.endpoint_url
        assert s3_client.access_key_id == s3.access_key_id
        assert s3_client.track_files

    def test_s3_client_creation_invalid_bucket(self):
        with pytest.raises(ValueError, match="is not the platform storage"):
            S3ClientFactory.create_client_for_bucket("nonexistent-bucket")

    @pytest.mark.parametrize("physical", [False, True], ids=["storage-id", "bucket-name"])
    async def test_bucket_config_key_on_factory_client(self, physical: bool):
        bucket = get_settings().s3.bucket_name
        async with S3ClientFactory.create_client_for_bucket(bucket if physical else PLATFORM_STORAGE_ID) as client:
            assert client.require_bucket_config_key() == PLATFORM_STORAGE_ID
            assert client.bucket_name == bucket

    async def test_default_s3_client(self, s3_client, s3_object_key):
        key = s3_object_key("default.txt")
        assert await s3_client.upload_bytes(b"Default client test", key)
        assert await s3_client.file_exists(key)
        assert await s3_client.file_exists(key, bucket=get_settings().s3.bucket_name)
        with pytest.raises(ValueError, match="Bucket is not specified"):
            await s3_client.file_exists(key, bucket="")

    async def test_upload_and_download_bytes(self, s3_client, s3_object_key):
        data = b"Test file content for S3 integration test"
        key = s3_object_key("bytes.txt")
        assert await s3_client.upload_bytes(
            data, key, content_type="text/plain", metadata={"test": "integration", "source": "pytest"},
        )
        assert await s3_client.file_exists(key)
        assert await s3_client.download_bytes(key) == data
        info = await s3_client.get_object_metadata(key)
        assert info.content_length == len(data)
        assert info.metadata["source"] == "pytest"

    @pytest.mark.parametrize("multipart", [False, True], ids=["single", "multipart"])
    async def test_upload_file_from_disk(self, s3_client, s3_object_key, tmp_path: Path, unique_id: str, multipart: bool):
        key = s3_object_key("disk.txt")
        source = tmp_path / "input"
        target = tmp_path / "output"
        data = b"Test file content from disk"
        if multipart:
            data += bytes(get_settings().files.chunk_size_bytes)
        _ = source.write_bytes(data)
        assert await s3_client.upload_file(source, key, content_type="text/plain", metadata={"case": unique_id})
        assert await s3_client.file_exists(key)
        assert await s3_client.download_file(key, target)
        assert target.read_bytes() == data
        info = await s3_client.get_object_metadata(key)
        assert info.content_type == "text/plain"
        assert info.metadata["case"] == unique_id

    async def test_multipart_abort_does_not_publish_partial_file(self, s3_client, s3_object_key):
        key = s3_object_key("aborted")
        with pytest.raises(ValueError, match="rejected"):
            async with s3_client.multipart_writer(key, content_type="text/plain") as write:
                await write(b"partial")
                raise ValueError("rejected")
        assert not await s3_client.file_exists(key)

    async def test_list_objects(self, s3_client, s3_object_key):
        keys = [s3_object_key(f"file_{i}.txt") for i in range(3)]
        for key in keys:
            assert await s3_client.upload_bytes(key.encode(), key, content_type="text/plain")
        prefix = keys[0].rsplit("/", 1)[0] + "/"
        objects = await s3_client.list_objects(prefix=prefix, max_keys=10)
        assert sorted(obj.key for obj in objects) == keys

    async def test_copy_object(self, s3_client, s3_object_key):
        source = s3_object_key("source.txt")
        target = s3_object_key("target.txt")
        data = b"Content for copy test"
        assert await s3_client.upload_bytes(data, source)
        assert await s3_client.copy_object(source, target)
        for key in (source, target):
            assert await s3_client.file_exists(key)
            assert await s3_client.download_bytes(key) == data

    async def test_presigned_url_generation(self, s3_client, s3_object_key):
        key = s3_object_key("presigned.txt")
        assert await s3_client.upload_bytes(b"Content for presigned URL test", key)
        for method, path, lifetime in (("get_object", key, 3600), ("put_object", key + ".upload", 1800)):
            url = await s3_client.generate_presigned_url(key=path, expiration=lifetime, method=method)
            assert url is not None
            assert urlparse(url).netloc == urlparse(s3_client.endpoint_url).netloc
            assert path in urlparse(url).path


@pytest.mark.usefixtures("di")
class TestS3WithDatabase:
    async def test_file_record_creation_and_storage(self, unique_id: str):
        file_record = FileRecord(
            file_id=f"test_{unique_id}",
            original_name="test-db-file.txt",
            s3_key=f"test/{unique_id}/db-file.txt",
            storage_id=PLATFORM_STORAGE_ID,
            content_type="text/plain",
            file_size=1024,
            uploaded_by="test_user",
            tags=["test", "integration"],
            metadata={"source": "pytest", "test_type": "integration"},
        )
        assert await FileRecord.set(file_record)
        try:
            stored = await FileRecord.get(file_record.file_id)
            assert stored is not None
            assert stored.file_id == file_record.file_id
            assert stored.original_name == file_record.original_name
            assert stored.s3_key == file_record.s3_key
            assert stored.url == file_record.url
            stored.status = FileStatus.UPLOADED
            assert await FileRecord.set(stored)
        finally:
            assert await FileRecord.delete_by_id(file_record.file_id)

    async def test_full_s3_workflow_with_db(self, s3_client, s3_object_key, unique_id: str):
        data = f"Integration test content {unique_id}".encode()
        file_id = f"integration_{unique_id}"
        key = s3_object_key(f"{file_id}.txt")
        record = FileRecord(
            file_id=file_id,
            original_name=f"{file_id}.txt",
            s3_key=key,
            storage_id=PLATFORM_STORAGE_ID,
            content_type="text/plain",
            file_size=len(data),
            uploaded_by="integration_test",
            tags=["integration", "test"],
            status=FileStatus.UPLOADING,
        )
        assert await FileRecord.set(record)
        try:
            uploaded = await s3_client.upload_bytes(
                data, key, content_type="text/plain", metadata={"file_id": file_id, "test": "integration"},
            )
            record.status = FileStatus.UPLOADED if uploaded else FileStatus.FAILED
            assert await FileRecord.set(record)
            assert uploaded
            assert await s3_client.file_exists(key)
            assert await s3_client.download_bytes(key) == data
            info = await s3_client.get_object_metadata(key)
            assert info.content_length == len(data)
            assert info.metadata["file_id"] == file_id
            assert record.url is not None
            assert f"/api/v1/files/download/{file_id}" in record.url
        finally:
            assert await FileRecord.delete_by_id(file_id)


class TestS3Configuration:
    def test_s3_config_structure(self):
        s3 = get_settings().s3
        assert s3.enabled
        assert s3.bucket_name
        assert s3.access_key_id
        assert s3.secret_access_key
        assert s3.region_name
        assert s3.provider

    @pytest.mark.parametrize("file_id", ["yandex_test", "aws_test", "s3_test"])
    def test_file_record_url_generation(self, file_id: str):
        record = FileRecord(
            file_id=file_id,
            original_name="test.txt",
            s3_key="files/test.txt",
            storage_id=PLATFORM_STORAGE_ID,
            content_type="text/plain",
            file_size=100,
        )
        assert f"/api/v1/files/download/{file_id}" in record.url
