"""CLI transfers one chunk at a time and aborts incomplete uploads."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest
from platform_sdk.context_store import PlatformContext
from platform_sdk.files_api import upload_file
from platform_sdk.http import PlatformClient


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["ok", "shorter", "longer", "replaced", "failure"])
async def test_upload_in_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    path = tmp_path / "attachment.dat"
    payload = b"abcdefg"
    path.write_bytes(payload)
    parts: list[bytes] = []
    events: list[str] = []

    def reject_full_read(source: Path) -> bytes:
        raise AssertionError(f"Unexpected whole file read of {source}")

    monkeypatch.setattr(Path, "read_bytes", reject_full_read)

    def dispatch(request: httpx.Request) -> httpx.Response:
        route = request.url.path.removeprefix("/flows/api/v1/files")
        events.append(request.method + " " + route)
        if route == "/upload-config":
            return httpx.Response(200, json={"chunk_size_bytes": 3})
        if route == "/uploads":
            init = json.loads(request.content)
            assert init["content_sha256_hex"] == hashlib.sha256(payload).hexdigest()
            assert init["file_size"] == len(payload)
            changes = {"shorter": b"abc", "longer": payload + b"h", "replaced": b"abcXefg"}
            if scenario in changes:
                path.write_bytes(changes[scenario])
            return httpx.Response(200, json={"upload_id": "batch"})
        if request.method == "PUT":
            assert route == f"/uploads/batch/parts/{len(parts) + 1}"
            if scenario == "failure":
                raise RuntimeError("write interrupted")
            parts.append(request.content)
            return httpx.Response(200, json={})
        if request.method == "DELETE":
            assert route == "/uploads/batch"
            return httpx.Response(204)
        assert route == "/uploads/batch/complete"
        return httpx.Response(200, json={"file_id": "saved"})

    context = PlatformContext(
        name="test", host="http://test", api_key="test", company_subdomain="system"
    )
    async with httpx.AsyncClient(
        base_url=context.host, transport=httpx.MockTransport(dispatch)
    ) as http:
        client = PlatformClient(context, timeout=10, http=http)
        upload = upload_file(client, path, segment="flows", spec={})
        if scenario == "ok":
            assert (await upload)["file_id"] == "saved"
            assert parts == [b"abc", b"def", b"g"]
            assert events[-1] == "POST /uploads/batch/complete"
        else:
            with pytest.raises(
                (ValueError, RuntimeError), match="changed during upload|write interrupted"
            ):
                await upload
            assert events[-1] == "DELETE /uploads/batch"
            assert "POST /uploads/batch/complete" not in events
