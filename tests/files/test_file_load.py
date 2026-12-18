"""Load probes use the same native reader and upload protocol as normal requests."""

import hashlib
import json
from mmap import ACCESS_READ, mmap
from pathlib import Path
from time import monotonic

import pytest
from reportlab.pdfgen.canvas import Canvas

from core.config import get_settings
from core.files.file_ref import FileRef
from core.files.reader import ReadFileArgs
from core.files.reader.engine import read_files_to_envelope
from tests.files.chunked_upload_helpers import (
    DEFAULT_FILES_API_PREFIX,
    chunked_upload_file,
    platform_auxiliary_upload_spec_json,
)
from tests.profiling.resources import ResourceCollector

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _report(name: str, usage: ResourceCollector, path: Path, first: float, coverage: int) -> None:
    usage.end_test(name, "passed")
    sample, = usage.samples
    measured = {
        **sample.as_json(), "first_result_s": first, "bytes": path.stat().st_size,
        "allocated_disk_bytes": path.stat().st_blocks * 512, "verified_units": coverage,
        "inference_cost": 0,
    }
    directory = Path("reports/files-acceptance/load")
    directory.mkdir(parents=True, exist_ok=True)
    _ = (directory / f"{name}.json").write_text(json.dumps(measured, indent=2) + "\n")


@pytest.mark.parametrize("pages", [10, 100, 1000])
async def test_native_pdf_coverage_under_load(tmp_path: Path, pages: int) -> None:
    path = tmp_path / "coverage.pdf"
    doc = Canvas(str(path))
    for index in range(pages):
        doc.drawString(20, 100, f"Delivery clause number {index:04} verified.")
        doc.showPage()
    doc.save()
    ref = FileRef(
        original_name=path.name, url=str(path), content_type="application/pdf", file_size=path.stat().st_size,
    )
    usage = ResourceCollector()
    usage.begin_test()
    started = monotonic()
    first = 0.0
    seen: list[int] = []
    while len(seen) < pages:
        start = len(seen)
        end = min(pages - 1, start + (99 if start else 0))
        window = (await read_files_to_envelope(
            [ref], ReadFileArgs(page_start=start, page_end=end, allow_models=False), tool_name="read_file",
        )).files[0]
        if not start:
            first = monotonic() - started
        assert window.success and window.coverage.scope_complete and not window.truncated, window.error
        assert window.page_layout.count == pages and window.pages_read == list(range(start, end + 1))
        assert len(window.results) == len(window.pages_read)
        for result in window.results:
            assert f"Delivery clause number {result.page:04} verified." in result.result
            seen.append(result.page)
    assert seen == list(range(pages))
    _report(f"pdf-{pages}", usage, path, first, len(seen))


async def test_upload_at_configured_limit(tmp_path: Path, frontend_client, auth_headers_system, frontend_di) -> None:
    size = get_settings().files.max_upload_bytes
    path = tmp_path / "boundary.bin"
    with path.open("wb") as target:
        target.write(b"begin")
        target.seek(size - 3)
        target.write(b"end")
    spec = platform_auxiliary_upload_spec_json(is_public=False)
    denied = await frontend_client.post(
        f"{DEFAULT_FILES_API_PREFIX}/uploads", headers=auth_headers_system,
        json={
            "original_name": path.name, "spec": json.loads(spec), "file_size": size + 1,
            "content_type": "application/octet-stream",
        },
    )
    assert denied.status_code in (400, 413, 422) and "upload_id" not in denied.json(), denied.text
    with path.open("rb") as stream, mmap(stream.fileno(), 0, access=ACCESS_READ) as content:
        checksum = hashlib.sha256(content).hexdigest()
        usage = ResourceCollector()
        usage.begin_test()
        started = monotonic()
        first = 0.0

        def record_first_part() -> None:
            nonlocal first
            first = monotonic() - started

        response = await chunked_upload_file(
            frontend_client, auth_headers_system, content=content, original_name=path.name,
            content_type="application/octet-stream", spec_json=spec, on_first_part=record_first_part,
        )
    assert response.status_code == 200, response.text
    meta = response.json()
    try:
        assert first > 0
        assert meta["checksum"] == checksum and meta["file_size"] == size
        _report("upload-limit", usage, path, first, size)
    finally:
        await frontend_di.files_service.delete(meta["file_id"])
