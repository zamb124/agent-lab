"""FileReader with isolated MockLLM responses and real document storage."""

from __future__ import annotations

import asyncio
import json
from base64 import b64decode, b64encode

import pytest
from fastapi import FastAPI

from apps.frontend.di import FrontendDi
from apps.office.di import OfficeDi
from core.ai.router_flow import ProxyTurn
from core.clients.sandbox_client import SandboxClient
from core.context.capability import capability_context
from core.di import require_di
from core.files.file_ref import FileRef
from core.files.operations import GrepFilesArgs, GrepResult, MarkdownSearch
from core.files.reader.engine import read_files_to_envelope
from core.files.reader.markdown import extract_markdown
from core.files.reader.models import (
    FileReadKind,
    ReadFileArgs,
    ReadFileEnvelope,
    ReadLane,
    RecognitionOptions,
)
from core.files.selection import FileSelection
from core.types import JsonObject
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.core.files.corpus.manifest import CORPUS_DIR
from tests.core.files.golden.bytes import pdf_printed_page, png_with_text
from tests.core.files.golden.store import (
    configure_file_reader_persist,
    read_stored_extract,
    store_golden_file,
)
from tests.fixtures.llm_runtime import CaptureMockLLM, SeedMockLLM

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.timeout(120),
    pytest.mark.usefixtures("office_app"),
]


@pytest.mark.parametrize("marker", [None, "1cefba49"], ids=["random", "small-print"])
async def test_live_vision_png_prints_marker(
    mock_llm_redis: SeedMockLLM,
    frontend_di: FrontendDi,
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
    await mock_llm_redis([token])
    extract = await read_stored_extract(file_ref, vision_model=None)
    assert extract.kind == FileReadKind.IMAGE
    assert extract.read_lane == ReadLane.VISION
    assert token in extract_markdown(extract)


async def test_live_vision_scanned_pdf_prints_marker(
    mock_llm_redis: SeedMockLLM,
    frontend_di: FrontendDi,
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
    await mock_llm_redis([token])
    extract = await read_stored_extract(file_ref, vision_model=None)
    assert extract.kind == FileReadKind.PDF
    assert extract.read_lane == ReadLane.HYBRID
    assert token in extract_markdown(extract)


async def test_live_mixed_photo_print_scan_and_native_pdf(
    mock_llm_redis: SeedMockLLM, frontend_di: FrontendDi, unique_id: str
) -> None:
    import pymupdf

    with pymupdf.open() as document:
        _ = document.new_page().insert_text(
            (36, 36), "Original payment schedule for the delivery of equipment"
        )
        native = document.tobytes()
    configure_file_reader_persist(frontend_di.files_service)
    refs = [
        await store_golden_file(
            frontend_di.files_service, raw=data, original_name=f"{unique_id}-{name}"
        )
        for name, data in [
            ("receipt.png", png_with_text("Insurance premium 2450")),
            ("photo.jpg", (CORPUS_DIR / "img/example.jpg").read_bytes()),
            ("scan.pdf", pdf_printed_page("Delivery costs 5700")),
            ("terms.pdf", native),
        ]
    ]
    args = ReadFileArgs(
        image_mode="describe",
        vision_model=None,
        vision_prompt=(
            "Transcribe all visible words and digits exactly. If there is no text in the image, "
            + "describe the main subject in English and clearly state that no text is visible."
        ),
    )
    await mock_llm_redis(
        ["Insurance premium 2450", "A flower. No text is visible.", "Delivery costs 5700"]
    )
    result = await read_files_to_envelope(refs, args, tool_name="read_file")
    assert result.success and len(result.files) == len(refs)
    assert [item.read_lane for item in result.files] == [
        ReadLane.VISION,
        ReadLane.VISION,
        ReadLane.HYBRID,
        ReadLane.TEXT,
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


async def test_live_page_summary_respects_instruction(
    mock_llm_redis: SeedMockLLM,
    mock_llm_capture: CaptureMockLLM,
    frontend_di: FrontendDi,
    unique_id: str,
    system_user_id: str,
) -> None:
    invoice = f"AB{unique_id[:8].upper()}"
    source = await store_golden_file(
        frontend_di.files_service,
        raw=f"Invoice number {invoice}. Amount 7351. Payment due within 19 days.".encode(),
        original_name=f"invoice_{unique_id}.txt",
    )
    args = ReadFileArgs(
        page_summarizations=True,
        summarization_prompt="Return only the exact invoice number. Omit the amount and payment terms.",
    )
    assert source.file_id
    request = capability_files_read_request(
        user_id=system_user_id, file_ids=[source.file_id], context_id=unique_id
    )
    await mock_llm_redis([f"===PAGE 0===\n{invoice}"])
    async with capability_context(request.context):
        turn = ProxyTurn.for_capability(request, kind="text_transform")
        result = (
            await read_files_to_envelope([source], args, tool_name="read_file", summary_turn=turn)
        ).files[0]
    assert result.success and result.page_summarizations_used, result.error
    requests = [json.dumps(call["messages"]) for call in await mock_llm_capture()]
    assert any(
        invoice in body and "7351" in body and "Return only the exact invoice number" in body
        for body in requests
    )
    assert invoice in result.results[0].result
    assert "7351" not in result.results[0].result


async def test_live_definition_change_references_dependent_clause(
    mock_llm_redis: SeedMockLLM,
    mock_llm_capture: CaptureMockLLM,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
) -> None:
    req = capability_files_read_request(user_id=system_user_id, file_ids=["template"])

    call = file_caller(sandbox_client.call, req)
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
    await mock_llm_redis(["Clause 4.7: the penalty deadline moved from 17 to 23 days."])
    report = await call(
        "compare",
        {
            "left": versions[0],
            "right": versions[1],
            "mode": "semantic",
            "original_name": f"{unique_id}-analysis.txt",
            "analysis": {
                "model": None,
                "prompt": "Give the number of the affected clause, both time limits as digits, and the impact on the penalty. Write in English.",
            },
        },
    )
    messages = json.dumps([call["messages"] for call in await mock_llm_capture()])
    for fragment in (
        "17 calendar days",
        "23 calendar days",
        "Give the number of the affected clause",
    ):
        assert fragment in messages
    assert report["changed"] and report["complete"]
    saved = FileRef.model_validate(report["file"])
    data = (await call("get_bytes", {"file_id": saved.file_id}))["content_base64"]
    assert isinstance(data, str)
    text = b64decode(data).decode().lower()
    assert "4.7" in text and "17" in text and "23" in text and "penalt" in text


async def test_live_search_across_scanned_lines(
    mock_llm_redis: SeedMockLLM, frontend_di: FrontendDi, unique_id: str
) -> None:
    configure_file_reader_persist(frontend_di.files_service)
    root = await store_golden_file(
        frontend_di.files_service,
        raw=pdf_printed_page("DELIVERY\nCOSTS", width=1200, height=400),
        original_name=f"terms_{unique_id}.pdf",
    )
    assert root.file_id
    ref = FileSelection(file_id=root.file_id, checksum=root.checksum)
    search = MarkdownSearch(
        GrepFilesArgs(
            refs=[ref],
            pattern="DELIVERY COSTS",
            join_lines=True,
            output="occurrences",
            recognition=RecognitionOptions(
                image_mode="ocr",
                vision_model=None,
                vision_prompt="Transcribe the two printed lines exactly. Preserve the line break. No commentary.",
            ),
        )
    )
    await mock_llm_redis(["DELIVERY\nCOSTS"])
    await search.scan(root, ref)
    assert search.result.complete, search.result
    (hit,) = search.result.matches
    assert hit.ref == ref and hit.page == hit.end_page == 0
    assert hit.end_line is not None and hit.end_line > hit.line
    assert hit.column == 1 and hit.end_column == 5


@pytest.mark.timeout(240)
async def test_live_replaced_scan_invalidates_cursor_and_search(
    mock_llm_redis: SeedMockLLM,
    frontend_di: FrontendDi,
    office_app: FastAPI,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
) -> None:
    request = capability_files_read_request(
        user_id=system_user_id, file_ids=["template"], context_id=unique_id
    )
    call = file_caller(sandbox_client.call, request)
    initial = png_with_text("INVOICE ALPHA PAYMENT 314", width=1200, height=400)
    updated = png_with_text("INVOICE BRAVO PAYMENT 827", width=1200, height=400)
    scan = FileRef.model_validate(
        await call(
            "create",
            {
                "original_name": f"{unique_id}.png",
                "content_mode": "base64",
                "content": b64encode(initial).decode(),
            },
        )
    )
    assert scan.file_id and scan.checksum
    ref: JsonObject = {"file_id": scan.file_id, "checksum": scan.checksum}
    recognition: JsonObject = {
        "image_mode": "ocr",
        "vision_model": None,
        "vision_prompt": "Transcribe the printed line verbatim, without commentary or formatting.",
    }

    async def recognize(operation: str, arguments: JsonObject) -> JsonObject:
        async with asyncio.timeout(90):
            return await call(operation, {"refs": [ref], **arguments})

    async def find(pattern: str) -> GrepResult:
        result = GrepResult.model_validate(
            await recognize("grep", {"pattern": pattern, "recognition": recognition})
        )
        assert result.complete and result.searched == 1 and not result.skipped, result
        return result

    await mock_llm_redis(["INVOICE ALPHA PAYMENT 314"] * 2)
    assert (await find("ALPHA")).matches
    first = ReadFileEnvelope.model_validate(await recognize("read", {**recognition, "budget": 8}))
    cursor = first.files[0].continuation.cursor
    assert cursor, first
    files = frontend_di.files_service
    replacement = await files.replace_content(
        await files.get(scan.file_id),
        updated,
        content_type="image/png",
        expected_checksum=scan.checksum,
    )
    assert replacement.file_id == scan.file_id and replacement.checksum != scan.checksum
    # The remote sandbox masks the exception. Verify the precise rejection at the Office boundary.
    owner = file_caller(require_di(office_app, OfficeDi).document_operations.invoke, request)
    with pytest.raises(ValueError, match="File changed since read"):
        _ = await owner("read", {"cursors": [cursor]})
    ref["checksum"] = replacement.checksum
    await mock_llm_redis(["INVOICE BRAVO PAYMENT 827"] * 3)
    assert not (await find("ALPHA")).matches
    (hit,) = (await find("BRAVO")).matches
    assert hit.ref.checksum == replacement.checksum
    current = ReadFileEnvelope.model_validate(await recognize("read", recognition))
    text = current.files[0].results[0].result
    assert "BRAVO" in text and "827" in text and "ALPHA" not in text and "314" not in text
