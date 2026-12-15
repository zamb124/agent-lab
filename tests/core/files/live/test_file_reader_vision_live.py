"""Live vision FileReader: печатный маркер в PNG и scanned PDF, без MockLLM."""

from __future__ import annotations

import os
from base64 import b64decode

import pytest

from apps.sandbox.di import SandboxDi
from core.files.file_ref import FileRef
from core.files.reader.engine import read_files_to_envelope
from core.files.reader.markdown import extract_markdown
from core.files.reader.models import FileReadKind, ReadFileArgs, ReadLane
from core.types import JsonObject
from tests.core.clients.live_llm_provider_helpers import (
    configured_smoke_model,
    disable_testing_mode,
)
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.core.files.corpus.manifest import CORPUS_DIR
from tests.core.files.golden.bytes import pdf_printed_page, png_with_text
from tests.core.files.golden.store import (
    configure_file_reader_persist,
    read_stored_extract,
    store_golden_file,
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.network,
    pytest.mark.timeout(120),
    pytest.mark.usefixtures("file_reader_billing_service"),
]


def _live_model() -> str:
    provider = os.environ.get("FILES_LIVE_PROVIDER", "google")
    model = os.environ.get("FILES_LIVE_MODEL") or configured_smoke_model(provider)
    if not model or model.startswith("mock-"):
        pytest.fail("Configure a real model for the live file tests")
    return f"{provider}:{model}"


@pytest.mark.parametrize("marker", [None, "1cefba49"], ids=["random", "small-print"])
async def test_live_vision_png_prints_marker(
    frontend_di,
    unique_id: str,
    marker: str | None,
) -> None:
    token = f"LIVE_OCR_{marker or unique_id}"
    configure_file_reader_persist(frontend_di.files_service)
    raw = png_with_text(token, width=1200, height=400)
    file_ref = await store_golden_file(
        frontend_di.files_service,
        raw=raw,
        original_name=f"live_ocr_{unique_id}.png",
    )
    with disable_testing_mode():
        extract = await read_stored_extract(file_ref, vision_model=_live_model())
    assert extract.kind == FileReadKind.IMAGE
    assert extract.read_lane == ReadLane.VISION
    assert token in extract_markdown(extract)


async def test_live_vision_scanned_pdf_prints_marker(
    frontend_di,
    unique_id: str,
) -> None:
    token = f"LIVE_OCR_{unique_id}"
    configure_file_reader_persist(frontend_di.files_service)
    raw = pdf_printed_page(token, width=1200, height=400)
    file_ref = await store_golden_file(
        frontend_di.files_service,
        raw=raw,
        original_name=f"live_ocr_{unique_id}.pdf",
    )
    with disable_testing_mode():
        extract = await read_stored_extract(file_ref, vision_model=_live_model())
    assert extract.kind == FileReadKind.PDF
    assert extract.read_lane == ReadLane.HYBRID
    assert token in extract_markdown(extract)


async def test_live_mixed_photo_print_scan_and_native_pdf(frontend_di, unique_id: str) -> None:
    import pymupdf

    with pymupdf.open() as document:
        _ = document.new_page().insert_text(
            (36, 36), "Original payment schedule for the delivery of equipment"
        )
        native = document.tobytes()
    configure_file_reader_persist(frontend_di.files_service)
    refs = [
        await store_golden_file(frontend_di.files_service, raw=data, original_name=f"{unique_id}-{name}")
        for name, data in [
            ("receipt.png", png_with_text("Insurance premium 2450")),
            ("photo.jpg", (CORPUS_DIR / "img/example.jpg").read_bytes()),
            ("scan.pdf", pdf_printed_page("Delivery costs 5700")),
            ("terms.pdf", native),
        ]
    ]
    args = ReadFileArgs(
        image_mode="describe",
        vision_model=_live_model(),
        vision_prompt=(
            "Transcribe all visible words and digits exactly. If there is no text in the image, "
            + "describe the main subject in English and clearly state that no text is visible."
        ),
    )
    with disable_testing_mode():
        result = await read_files_to_envelope(refs, args, tool_name="read_file")
    assert result.success and len(result.files) == len(refs)
    assert [item.read_lane for item in result.files] == [
        ReadLane.VISION, ReadLane.VISION, ReadLane.HYBRID, ReadLane.TEXT
    ]
    for item, ref in zip(result.files, refs, strict=True):
        assert item.ref and item.ref.file_id == ref.file_id and item.ref.checksum == ref.checksum
        assert item.coverage.scope_complete and item.pages_total == 1 and item.results[0].result
    receipt, photo, scan, original = [item.results[0].result for item in result.files]
    assert "2450" in receipt and "5700" in scan
    assert "flower" in photo.lower() and "text" in photo.lower()
    assert "Original payment schedule" in original
    assert result.files[-1].coverage.tree_complete
    assert all("platform-file:" in text for text in [receipt, photo, scan])


async def test_live_page_summary_respects_instruction(frontend_di, unique_id: str) -> None:
    invoice = f"AB{unique_id[:8].upper()}"
    source = await store_golden_file(
        frontend_di.files_service,
        raw=f"Invoice number {invoice}. Amount 7351. Payment due within 19 days.".encode(),
        original_name=f"invoice_{unique_id}.txt",
    )
    args = ReadFileArgs(
        page_summarizations=True,
        summarization_model=_live_model(),
        summarization_prompt="Return only the exact invoice number. Omit the amount and payment terms.",
    )
    with disable_testing_mode():
        result = (await read_files_to_envelope([source], args, tool_name="read_file")).files[0]
    assert result.success and result.page_summarizations_used, result.error
    assert invoice in result.results[0].result
    assert "7351" not in result.results[0].result


async def test_live_definition_change_references_dependent_clause(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    req = capability_files_read_request(user_id=system_user_id, file_ids=["template"])

    call = file_caller(sandbox_di, req)
    versions: list[JsonObject] = []
    for days in [17, 23]:
        content = (
            "4.7 Seller must pay a penalty if dispatch misses the Dispatch Window.\n"
            "5. Notices must be sent by email.\n6. Signatures.\n"
            "Signed by the parties.\nAppendix A\nDefinitions\n"
            f"Dispatch Window means {days} calendar days after payment."
        )
        result = await call(
            "create",
            {"original_name": f"{unique_id}-{days}.txt", "content_mode": "raw", "content": content},
        )
        versions.append({"file_id": result["file_id"], "checksum": result["checksum"]})
    with disable_testing_mode():
        report = await call(
            "compare",
            {
                "left": versions[0],
                "right": versions[1],
                "mode": "semantic",
                "original_name": f"{unique_id}-analysis.txt",
                "analysis": {
                    "model": _live_model(),
                    "prompt": "Give the number of the affected clause, both time limits as digits, and the impact on the penalty. Write in English.",
                },
            },
        )
    assert report["changed"] and report["complete"]
    saved = FileRef.model_validate(report["file"])
    data = (await call("get_bytes", {"file_id": saved.file_id}))["content_base64"]
    assert isinstance(data, str)
    text = b64decode(data).decode().lower()
    assert "4.7" in text and "17" in text and "23" in text and "penalt" in text
