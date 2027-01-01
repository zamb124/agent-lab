"""HTTP client for cross-process file operations + get_bytes via shared FileRecord.

Upload/register идут на Files API **целевого сервиса** (не frontend-канон).
`get_bytes` читает shared FileRecord напрямую.
"""

from __future__ import annotations

from urllib.parse import quote

from core.clients.service_client import ServiceClient
from core.files.create_spec import FileCreateSpec
from core.files.file_ref import FileRef
from core.files.models import FileRecord
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from core.files.urls import files_api_target
from core.types import JsonObject, require_json_object


class FilesClient:
    _http_service: str
    _prefix: str

    def __init__(
        self,
        service_client: ServiceClient,
        *,
        service: str | None = None,
    ) -> None:
        """
        Args:
            service: имя процесса (`networkle`, `office`) или public segment (`documents`).
                None → segment текущего процесса.
        """
        self._http: ServiceClient = service_client
        self._http_service, self._prefix = files_api_target(service)

    async def get_metadata(self, file_id: str) -> FileRef:
        """Read a reference via the service's normal file access checks."""
        raw = await self._http.get(self._http_service, f"{self._prefix}/{quote(file_id, safe='')}")
        return FileRef.model_validate(raw)

    async def get_record(self, file_id: str) -> FileRecord:
        if file_id.strip() == "":
            raise ValueError("FilesClient.get_record: file_id required")
        record = await FileRecord.get(file_id)
        if record is None:
            raise ValueError(f"File not found: {file_id}")
        return record

    async def create(
        self,
        spec: FileCreateSpec,
        data: bytes,
        *,
        original_name: str,
        content_type: str,
    ) -> FileRef:
        if len(data) == 0:
            raise ValueError("FilesClient.create: empty data")
        if original_name.strip() == "":
            raise ValueError("FilesClient.create: original_name required")
        if content_type.strip() == "":
            raise ValueError("FilesClient.create: content_type required")

        prefix = self._prefix
        init_payload: JsonObject = {
            "spec": require_json_object(spec.model_dump(mode="json"), "spec"),
            "original_name": original_name,
            "content_type": content_type,
            "file_size": len(data),
        }
        init_response = await self._http.post(
            self._http_service,
            f"{prefix}/uploads",
            json=init_payload,
            timeout=120.0,
        )
        init_body = require_json_object(init_response, "chunked upload init")
        upload_id = init_body.get("upload_id")
        if not isinstance(upload_id, str) or upload_id == "":
            raise ValueError("chunked upload init: upload_id required")
        chunk_size_raw = init_body.get("chunk_size_bytes")
        if not isinstance(chunk_size_raw, int) or chunk_size_raw < 1:
            raise ValueError("chunked upload init: chunk_size_bytes required")

        offset = 0
        part_number = 1
        while offset < len(data):
            end = min(offset + chunk_size_raw, len(data))
            part = data[offset:end]
            _ = await self._http.put(
                self._http_service,
                f"{prefix}/uploads/{upload_id}/parts/{part_number}",
                content=part,
                headers={"Content-Type": "application/octet-stream"},
                timeout=120.0,
            )
            offset = end
            part_number += 1

        complete_response = await self._http.post(
            self._http_service,
            f"{prefix}/uploads/{upload_id}/complete",
            timeout=120.0,
        )
        return FileRef.model_validate(complete_response)

    async def register_s3(
        self,
        spec: FileCreateSpec,
        *,
        s3_key: str,
        storage_id: str,
        original_name: str,
        content_type: str,
        file_size: int,
    ) -> FileRef:
        body: JsonObject = {
            "spec": require_json_object(spec.model_dump(mode="json"), "spec"),
            "s3_key": s3_key,
            "storage_id": storage_id,
            "original_name": original_name,
            "content_type": content_type,
            "file_size": file_size,
        }
        response = await self._http.post(
            self._http_service,
            f"{self._prefix}/register-s3",
            json=body,
            timeout=120.0,
        )
        return FileRef.model_validate(response)

    async def get_bytes(self, file_id: str) -> bytes:
        record = await self.get_record(file_id)
        if record.storage_id == "" or record.s3_key == "":
            raise ValueError(f"File {file_id} has empty storage_id/s3_key")
        if record.company_id is None or record.company_id == "":
            raise ValueError(f"File {file_id} has no company_id")
        handle = await FileGate().open_record(
            record,
            SystemPrincipal(company_id=record.company_id),
        )
        return await handle.read_bytes()
