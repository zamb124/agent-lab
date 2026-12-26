"""Real CLI multipart uploads against the HTTP server and SeaweedFS."""

import hashlib
import json
from pathlib import Path

import httpx2
import pytest
from platform_sdk.context_store import PlatformContext
from platform_sdk.errors import PlatformCliError
from platform_sdk.files_api import upload_file
from platform_sdk.http import PlatformClient

from tests.files.chunked_upload_helpers import platform_auxiliary_upload_spec_json


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["ok", "shorter", "longer", "replaced", "failure"])
async def test_upload_in_parts(
    tmp_path: Path, scenario: str, unique_id: str, frontend_client_http, auth_token_system
) -> None:
    root = "/frontend/api/v1/files"
    base = str(frontend_client_http.base_url)
    headers = {"Authorization": "Bearer " + auth_token_system}
    config = await frontend_client_http.get(root + "/upload-config", headers=headers)
    assert config.status_code == 200
    size = config.json()["chunk_size_bytes"]
    path = tmp_path / f"{unique_id}.bin"
    payload = b"a" * size + unique_id.encode()
    path.write_bytes(payload)
    endpoint = ""
    parts = []
    aborted = []

    async def observe(response: httpx2.Response) -> None:
        nonlocal endpoint
        route = response.request.url.path
        if route == root + "/uploads" and response.status_code == 200:
            await response.aread()
            endpoint = route + "/" + response.json()["upload_id"]
            # Change the actual disk file after the server accepted its original checksum.
            if scenario == "shorter":
                path.write_bytes(payload[:-1])
            elif scenario == "longer":
                path.write_bytes(payload + b"x")
            elif scenario == "replaced":
                path.write_bytes(b"x" + payload[1:])
            elif scenario == "failure":
                cancelled = await frontend_client_http.delete(endpoint, headers=headers)
                assert cancelled.status_code == 204
        if response.request.method == "PUT" and response.status_code == 200:
            await response.aread()
            parts.append(response.json()["size"])
        if response.request.method == "DELETE":
            aborted.append(route)

    context = PlatformContext("test", base, auth_token_system, "system")
    async with httpx2.AsyncClient(
        base_url=base, trust_env=False, event_hooks={"response": [observe]}
    ) as http:
        client = PlatformClient(context, timeout=45, http=http)
        spec = json.loads(platform_auxiliary_upload_spec_json(is_public=False))
        upload = upload_file(client, path, segment="frontend", spec=spec)
        if scenario == "ok":
            file_id = (await upload)["file_id"]
            assert parts == [size, len(unique_id.encode())] and not aborted
            downloaded = await frontend_client_http.get(
                f"{root}/download/{file_id}", headers=headers
            )
            assert downloaded.status_code == 200
            assert hashlib.sha256(downloaded.content).digest() == hashlib.sha256(payload).digest()
        else:
            if scenario == "failure":
                with pytest.raises(PlatformCliError) as error:
                    await upload
                assert error.value.http_status == 400
            else:
                with pytest.raises(ValueError, match="changed during upload"):
                    await upload
            assert endpoint and aborted == [endpoint]
            complete = await frontend_client_http.post(endpoint + "/complete", headers=headers)
            assert complete.status_code == 400
