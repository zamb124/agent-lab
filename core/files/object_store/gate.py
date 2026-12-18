"""Единственный вход к байтам: политика, затем клиент хранилища записи."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import NoReturn

from botocore.exceptions import ClientError

from core.authz.service import AuthzService
from core.errors.boundary import PlatformNotFoundError, PlatformUnavailableError
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord
from core.files.object_store.policy import authorize_file
from core.files.object_store.pool import client_for
from core.files.object_store.principals import FilePrincipal
from core.files.object_store.resolved import ResolvedStorage, resolve_platform_storage
from core.files.object_store.resolver import resolve_for_record, resolve_for_write
from core.files.object_store.s3_client import S3Client, S3ObjectMetadata, is_missing_object


@dataclass(frozen=True, slots=True)
class EgressTarget:
    storage_id: str
    bucket_name: str
    endpoint_url: str
    region_name: str
    access_key_id: str
    secret_access_key: str
    path_style: bool


_STORAGE_DOWN = frozenset(
    {
        "EndpointConnectionError",
        "ConnectTimeoutError",
        "ReadTimeoutError",
        "ConnectionClosedError",
        "ClientConnectorError",
        "ClientOSError",
        "ServerTimeoutError",
        "ServerDisconnectedError",
    }
)


def raise_storage_unavailable(exc: Exception) -> NoReturn:
    if type(exc).__name__ in _STORAGE_DOWN:
        raise PlatformUnavailableError("object storage is unavailable") from exc
    raise exc


def raise_object_read_error(exc: Exception) -> NoReturn:
    """Переводит ошибку чтения объекта в граничные `not_found`/`unavailable`.

    Ключ объекта не попадает в detail: layout бакета не является публичным
    контрактом, а вызывающий сервис добавляет доменный контекст.
    """
    if isinstance(exc, ClientError):
        if is_missing_object(exc):
            raise PlatformNotFoundError("object not found in object storage") from exc
        raise PlatformUnavailableError("object storage is unavailable") from exc
    raise_storage_unavailable(exc)


class PlatformObjectHandle:
    """Handle объекта платформенного бакета без `FileRecord`.

    Используется для платформенных артефактов, которые не являются файлами
    компании (например, публичные дистрибутивы). Вызывающий код обязан сам
    ограничить допустимые ключи до отдачи байтов наружу.
    """

    def __init__(self, client: S3Client, object_key: str) -> None:
        self._client: S3Client = client
        self._object_key: str = object_key

    async def metadata(self) -> S3ObjectMetadata:
        try:
            return await self._client.get_object_metadata(self._object_key)
        except Exception as exc:
            raise_object_read_error(exc)

    async def stream(self, byte_range: str | None = None) -> AsyncIterator[bytes]:
        try:
            body = await self._client.open_object_body(self._object_key, byte_range=byte_range)
            try:
                while True:
                    chunk = await body.read(1024 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                body.close()
        except Exception as exc:
            raise_object_read_error(exc)


class FileHandle:
    record: FileRecord
    _client: S3Client
    _object_key: str

    def __init__(self, record: FileRecord, client: S3Client, object_key: str | None = None) -> None:
        self.record = record
        self._client = client
        self._object_key = record.s3_key if object_key is None else object_key

    def with_key(self, object_key: str) -> FileHandle:
        """Handle на производный объект записи (вариант изображения) — та же запись, другой ключ."""
        return FileHandle(self.record, self._client, object_key)

    async def read_bytes(self) -> bytes:
        try:
            return await self._client.download_bytes(self._object_key)
        except Exception as exc:
            raise_storage_unavailable(exc)

    async def stream(self, byte_range: str | None = None) -> AsyncIterator[bytes]:
        body = await self._client.open_object_body(self._object_key, byte_range=byte_range)
        while True:
            chunk = await body.read(1024 * 1024)
            if not chunk:
                break
            yield chunk

    async def signed_read_url(self, *, expiration: int) -> str:
        """Short-lived read access for an external processor of this authorized object."""
        return await self._client.generate_presigned_url(key=self._object_key, expiration=expiration)

    async def head(self) -> tuple[int, str]:
        meta = await self._client.get_object_metadata(self._object_key)
        return meta.content_length, meta.content_type


class FileGate:
    _authz: AuthzService | None

    def __init__(self, authz: AuthzService | None = None) -> None:
        self._authz = authz

    async def open(self, file_id: str, principal: FilePrincipal) -> FileHandle:
        record = await FileRecord.get(file_id)
        if record is None:
            raise PlatformNotFoundError(f"file not found: {file_id}")
        return await self.open_record(record, principal)

    async def open_record(self, record: FileRecord, principal: FilePrincipal) -> FileHandle:
        await authorize_file(record, principal, self._authz)
        resolved = await resolve_for_record(record)
        client = await client_for(resolved)
        return FileHandle(record, client)

    async def open_platform_object(self, object_key: str) -> PlatformObjectHandle:
        """Открывает объект платформенного бакета, не представленный `FileRecord`.

        Проверки публичности/whitelist остаются на вызывающем сервисе: gate
        отвечает только за единый путь к байтам и ошибки хранилища.
        """
        parts = object_key.split("/")
        if (
            object_key == ""
            or object_key.startswith("/")
            or "\\" in object_key
            or any(part in ("", ".", "..") for part in parts)
        ):
            raise ValueError("object_key must be a relative S3 key without dot segments")
        try:
            resolved = resolve_platform_storage()
        except ValueError as exc:
            raise PlatformUnavailableError("object storage is not configured") from exc
        return PlatformObjectHandle(await client_for(resolved), object_key)

    async def client_for_write(
        self, company_id: str, source_kind: FileSourceKind
    ) -> tuple[ResolvedStorage, S3Client]:
        resolved = await resolve_for_write(company_id, source_kind)
        return resolved, await client_for(resolved)

    async def client_for_storage_id(self, storage_id: str, *, record: FileRecord) -> S3Client:
        resolved = await resolve_for_record(record)
        if resolved.storage_id != storage_id:
            raise PlatformNotFoundError(f"file storage {record.storage_id} is not {storage_id}")
        return await client_for(resolved)

    async def egress_target(self, company_id: str, source_kind: FileSourceKind) -> EgressTarget:
        resolved = await resolve_for_write(company_id, source_kind)
        return EgressTarget(
            storage_id=resolved.storage_id,
            bucket_name=resolved.bucket_name,
            endpoint_url=resolved.endpoint_url,
            region_name=resolved.region_name,
            access_key_id=resolved.access_key_id,
            secret_access_key=resolved.secret_access_key,
            path_style=resolved.path_style,
        )
