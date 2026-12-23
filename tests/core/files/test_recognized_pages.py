"""The same assertions run with a deterministic model and a live vision provider."""

from __future__ import annotations

import subprocess
from base64 import b64decode
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document

from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClientError
from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import FileRef
from core.files.reader.engine import read_files_to_envelope
from core.files.reader.models import (
    ReadFileArgs,
    ReadFileEnvelope,
)
from core.files.selection import FileSelection
from core.types import JsonObject, parse_json_object
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.core.files.golden.bytes import png_with_text
from tests.core.files.live.model import live_file_model
from tests.fixtures.llm_runtime import SeedMockLLM, production_llm_env
from tests.networkle.memory_test_helpers import (
    SUBJECT,
    commit_evidence,
    ensure_memory_namespace,
    preview_evidence,
    recall_evidence,
)
from tests.office.access_helpers import create_private_catalog, patch_access_members
from tests.office.helpers import upload_office_file_bytes

# The two sample forms share a field schema. Do not supply either value to the recognizer.
FIELD_PROMPT = (
    "Extract the uppercase heading and the numeric value into two fields. Output exactly one line "
    "using the format <heading> <number> with one space between the two fields. No brackets or commentary."
)

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("office_app")]


@pytest.mark.real_taskiq
@pytest.mark.parametrize("live", [False, pytest.param(True, marks=[pytest.mark.network, pytest.mark.live_file_worker])], ids=["local", "live"])
async def test_archive_scan_memory_proof_reopens_and_revokes(
    live: bool, mock_llm_redis: SeedMockLLM,
    sandbox_client: SandboxClient, networkle_client, office_client, auth_headers_system, auth_headers_system_user2,
    system_user_id: str, system_user2_id: str, unique_id: str,
) -> None:
    owner, peer = auth_headers_system, auth_headers_system_user2
    namespace = f"scan-{unique_id}"
    await ensure_memory_namespace(networkle_client, owner, namespace)
    catalog = await create_private_catalog(office_client, owner, unique_id)
    marker = "PAYMENT 314"
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name in ("terms", "appendix"):
            archive.writestr(f"docs/{name}.png", png_with_text(marker, width=1200, height=400))
    data = buffer.getvalue()
    upload = await upload_office_file_bytes(
        office_client, owner, filename=f"{unique_id}.zip", content_type="application/zip", content=data,
    )
    fid = upload["file_id"]
    assert isinstance(fid, str)
    bind = await office_client.post(
        "/documents/api/v1/documents", headers=owner,
        json={"file_id": fid, "title": unique_id, "catalog_id": catalog},
    )
    assert bind.status_code == 200, bind.text
    root = FileSelection(file_id=fid, checksum=compute_content_checksum_sha256(data))
    call = file_caller(sandbox_client.call, capability_files_read_request(
        user_id=system_user_id, file_ids=[fid], context_id=unique_id,
    ))
    directory = ReadFileEnvelope.model_validate(await call("read", {"refs": [root.model_dump(mode="json")]}))
    member = directory.files[0].nested[0].ref
    assert member and member.path == ["entry-0"]
    if not live:
        await mock_llm_redis([{"type": "text", "content": marker}])
    ocr = ReadFileEnvelope.model_validate(await call("read", {
        "refs": [member.model_dump(mode="json")], "image_mode": "ocr", "pin_ocr": True,
        "vision_model": live_file_model() if live else None, "vision_prompt": FIELD_PROMPT,
    }))
    scan, = ocr.files
    assert scan.success and len(scan.results) == 1, (scan.error, scan.warnings)
    page, = scan.results
    assert page.ocr_ref and page.ocr_ref.ocr_id and marker in page.result
    address = page.ocr_ref.model_dump(mode="json")
    offset = page.result.index(marker)
    passage = {"ref": address, "start": offset, "end": offset + len(marker), "subject": SUBJECT}
    packet, preview = await preview_evidence(networkle_client, owner, namespace, [passage])
    assert preview[0]["excerpt"] == marker
    editable = FileRef.model_validate(await call("create", {
        "parts": [address], "original_name": f"editable-{unique_id}.docx",
    }))
    encoded = (await call("get_bytes", {"file_id": editable.file_id}))["content_base64"]
    assert isinstance(encoded, str)
    word = Document(BytesIO(b64decode(encoded)))
    assert any(marker in paragraph.text for paragraph in word.paragraphs) and not word.inline_shapes
    proof, = await commit_evidence(networkle_client, owner, packet)
    assert proof["evidence"]["ref"] == address
    path = f"/documents/api/v1/documents/{fid}/access"
    await patch_access_members(
        office_client, owner, resource_path=path, members=[{"user_id": system_user2_id, "relation": "viewer"}],
    )
    read_as_peer = file_caller(sandbox_client.call, capability_files_read_request(
        user_id=system_user2_id, file_ids=[fid], context_id=unique_id,
    ))
    visible = await recall_evidence(networkle_client, peer, namespace)
    assert visible[proof["fact_id"]]["content"] == marker
    params: JsonObject = {"refs": [address], "allow_models": False}
    reopened = ReadFileEnvelope.model_validate(await read_as_peer("read", params))
    assert reopened.files[0].results[0].result == page.result
    swapped = ReadFileEnvelope.model_validate(await read_as_peer("read", {
        "refs": [{**address, "path": ["entry-1"]}], "allow_models": False,
    }))
    assert not swapped.files[0].success and not swapped.files[0].results
    await patch_access_members(office_client, owner, resource_path=path, members=[])
    assert proof["fact_id"] not in await recall_evidence(networkle_client, peer, namespace)
    with pytest.raises(ServiceClientError) as denied:
        await read_as_peer("read", params)
    assert denied.value.status_code == 403 and denied.value.response_text
    error = parse_json_object(denied.value.response_text)
    assert error["code"] == "authz_denied"
    assert f"document_file:{fid}" in str(error["detail"])
    assert marker not in denied.value.response_text
    assert proof["fact_id"] in await recall_evidence(networkle_client, owner, namespace)


@pytest.mark.parametrize("live", [False, pytest.param(True, marks=pytest.mark.network)], ids=["local", "live"])
async def test_video_frame_caption_reports_unsampled_intervals(tmp_path: Path, live: bool, mock_llm_with_queue) -> None:
    token = "DELIVERY 842"
    image = tmp_path / "caption.png"
    _ = image.write_bytes(png_with_text(token, width=1200, height=400))
    movie = tmp_path / "titles.mp4"
    _ = subprocess.run([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-loop", "1", "-i", str(image), "-t", "2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", str(movie),
    ], check=True)
    ref = FileRef(
        original_name=movie.name, url=str(movie), content_type="video/mp4", file_size=movie.stat().st_size,
    )
    if not live:
        _ = mock_llm_with_queue([token])
    with production_llm_env() if live else nullcontext():
        result = (await read_files_to_envelope(
            [ref], ReadFileArgs(
                image_mode="ocr", vision_model=live_file_model() if live else None,
                vision_prompt=FIELD_PROMPT,
            ), tool_name="read_file",
        )).files[0]
    assert result.success, result.error
    assert result.page_layout.unit == "segment" and result.status == "partial"
    assert not result.coverage.scope_complete
    frame, = result.results
    assert frame.label == "00:00:00.000 – 00:00:02.000"
    assert "Аудиодорожки нет" in frame.result and "Речь" not in frame.result
    assert token in frame.result and "Текст кадра" in frame.result and "не проверены" in frame.result
