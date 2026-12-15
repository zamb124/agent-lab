"""Capability files.read: ReadFileEnvelope, page_summarizations, nested parts, extra=forbid."""

from __future__ import annotations

from base64 import b64decode, b64encode
from collections.abc import Awaitable, Callable
from io import BytesIO
from zipfile import ZipFile

import pytest

from apps.frontend.di import FrontendDi
from apps.sandbox.di import SandboxDi
from core.clients.llm.mock import MockLLM
from core.errors.boundary import PlatformAccessDeniedError, PlatformNotFoundError
from core.files.file_ref import FileRef
from core.files.models import FileRecord
from core.files.operations import GrepResult
from core.files.read_preview import build_stored_file_text_preview
from core.files.reader.models import FileSelection, ReadFileEnvelope
from core.types import JsonObject, require_json_array, require_json_object
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.core.files.golden.bytes import pdf_text_and_embedded_image, png_with_text
from tests.fixtures.s3 import require_s3_configured

_TEXT = "fake-text.txt"
_EMBEDDED_PDF = "pdf/embedded-images.pdf"


@pytest.mark.asyncio
@pytest.mark.timeout(180)
@pytest.mark.usefixtures("file_reader_billing_service")
async def test_files_read_page_summarizations_and_parts(
    sandbox_di: SandboxDi,
    frontend_di: FrontendDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_with_queue: Callable[[list[str]], MockLLM],
) -> None:
    require_s3_configured()
    entry = next(e for e in POSITIVE if e.relative_path == _EMBEDDED_PDF)
    file_ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    assert file_ref.file_id is not None
    _ = mock_llm_with_queue(
        [
            "===PAGE 0===\nMOCK_PAGE_SUMMARY",
            "===PAGE 1===\nMOCK_PAGE_SUMMARY",
            "===PAGE 2===\nMOCK_PAGE_SUMMARY",
            "===PAGE 3===\nMOCK_PAGE_SUMMARY",
        ]
    )

    response = await sandbox_di.capability_registry.call(
        capability_files_read_request(
            user_id=system_user_id,
            file_ids=[file_ref.file_id],
            page_end=-1,
            extra_kwargs={
                "page_summarizations": True,
                "nested_mode": "parts",
            },
        )
    )
    assert response.status == "ok"
    body = require_json_object(response.result, "files.read.result")
    assert body["tool"] == "read_file"
    files = require_json_array(body["files"], "files")
    file_result = require_json_object(files[0], "files[0]")
    assert file_result["success"] is True
    assert file_result["page_summarizations_used"] is True
    results = require_json_array(file_result["results"], "results")
    assert results
    first = require_json_object(results[0], "results[0]")
    assert first["content_mode"] == "summary"
    assert "MOCK_PAGE_SUMMARY" in str(first["result"])
    nested = require_json_array(file_result["nested"], "nested")
    assert nested
    with_bytes = [
        item
        for item in nested
        if isinstance(require_json_object(item, "nested[]").get("bytes_b64"), str)
        and str(require_json_object(item, "nested[]")["bytes_b64"]).strip()
    ]
    assert with_bytes, "nested_mode=parts must keep bytes_b64 on nested images"


@pytest.mark.asyncio
@pytest.mark.timeout(60)
@pytest.mark.usefixtures("file_reader_billing_service")
async def test_files_read_rejects_unknown_kwarg(
    sandbox_di: SandboxDi,
    frontend_di: FrontendDi,
    system_user_id: str,
    unique_id: str,
) -> None:
    require_s3_configured()
    entry = next(e for e in POSITIVE if e.relative_path == _TEXT)
    file_ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    assert file_ref.file_id is not None

    with pytest.raises(ValueError, match="Extra inputs|unknown_kwarg"):
        _ = await sandbox_di.capability_registry.call(
            capability_files_read_request(
                user_id=system_user_id,
                file_ids=[file_ref.file_id],
                extra_kwargs={"unknown_kwarg": True},
            )
        )


@pytest.mark.asyncio
@pytest.mark.timeout(60)
@pytest.mark.usefixtures("file_reader_billing_service")
async def test_files_read_rejects_legacy_file_id(
    sandbox_di: SandboxDi,
    system_user_id: str,
) -> None:
    with pytest.raises(ValueError, match="file_ids"):
        _ = await sandbox_di.capability_registry.call(
            capability_files_read_request(
                user_id=system_user_id,
                file_ids=["ignored"],
            ).model_copy(
                update={
                    "kwargs": {"file_id": "legacy-id"},
                }
            )
        )


async def test_read_cursor_roundtrip(
    sandbox_di: SandboxDi, frontend_di: FrontendDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    entry = next(e for e in POSITIVE if e.relative_path == _TEXT)
    ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    assert ref.file_id
    req = capability_files_read_request(user_id=system_user_id, file_ids=[ref.file_id])
    call = sandbox_di.capability_registry.call
    full = ReadFileEnvelope.model_validate((await call(req)).result)
    expected = "".join(page.result for page in full.files[0].results)
    assert len(expected) > 5
    limit = max(2, len(expected) // 3)
    part = req.model_copy(
        update={
            "kwargs": {
                "refs": [{"file_id": ref.file_id, "checksum": ref.checksum}],
                "budget": limit,
            }
        }
    )
    restored = ""
    for _ in range(6):
        env = ReadFileEnvelope.model_validate((await call(part)).result)
        assert 0 < env.result_chars_returned <= limit
        file = env.files[0]
        restored += "".join(page.result for page in file.results)
        if file.complete:
            break
        cursor = file.continuation.cursor
        assert cursor
        part = req.model_copy(update={"kwargs": {"cursors": [cursor]}})
    else:
        pytest.fail("Cursor did not reach the end")
    assert restored == expected


async def test_file_operations_preserve_session_and_versions(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    req = capability_files_read_request(user_id=system_user_id, file_ids=["template"])

    call = file_caller(sandbox_di, req)
    first = FileRef.model_validate(
        await call(
            "create",
            {
                "content": "Срок оплаты 10 дней\nПодпись",
                "content_mode": "raw",
                "original_name": unique_id + "-one.txt",
            },
        )
    )
    assert first.file_id
    ref: JsonObject = {"file_id": first.file_id, "checksum": first.checksum}
    second = FileRef.model_validate(
        await call(
            "create", {"parts": [ref, "Приложение"], "original_name": unique_id + "-two.txt"}
        )
    )
    assert second.file_id
    other: JsonObject = {"file_id": second.file_id, "checksum": second.checksum}
    matches = GrepResult.model_validate(
        await call("grep", {"pattern": "ПРИЛОЖЕНИЕ", "ignore_case": True, "refs": [ref, other]})
    )
    assert matches.complete and matches.searched == 2
    assert [hit.file_id for hit in matches.matches] == [second.file_id]
    diff = await call(
        "compare", {"left": ref, "right": other, "original_name": unique_id + "-report.txt"}
    )
    assert diff["changed"] and diff["complete"]
    report = FileRef.model_validate(diff["file"])
    for output in [first, second, report]:
        assert output.file_id
        record = await FileRecord.get(output.file_id)
        assert record and record.source_kind == "flow_session" and record.catalog_id
        location = require_json_object(record.metadata["source_ref"], "source")
        assert (
            location["session_id"] == req.context.session_id
            and location["flow_id"] == req.context.flow_id
        )
    assert report.file_id
    record = await FileRecord.get(report.file_id)
    assert record and record.catalog_id
    scoped = GrepResult.model_validate(
        await call(
            "grep",
            {
                "catalog_id": record.catalog_id,
                "glob": unique_id + "-*.txt",
                "pattern": "Приложение",
            },
        )
    )
    assert second.file_id in [match.file_id for match in scoped.matches]
    catalog_part: JsonObject = {"catalog_id": record.catalog_id, "glob": unique_id + "-[ot]*.txt"}
    combined = FileRef.model_validate(
        await call(
            "create", {"original_name": unique_id + "-combined.txt", "parts": [catalog_part]}
        )
    )
    assert combined.file_id
    output = await FileRecord.get(combined.file_id)
    assert output and output.catalog_id == record.catalog_id
    origins = output.metadata["inputs"]
    assert isinstance(origins, list)
    assert [require_json_object(origin, "input")["file_id"] for origin in origins] == [
        first.file_id,
        second.file_id,
    ]
    assert [require_json_object(origin, "input")["checksum"] for origin in origins] == [
        first.checksum,
        second.checksum,
    ]
    assert record.metadata["inputs"] == origins
    snapshot = ReadFileEnvelope.model_validate(
        await call("read", {"file_ids": [combined.file_id]})
    ).files[0]
    assert snapshot.results[0].result.count("Срок оплаты") == 2
    assert snapshot.results[0].result.endswith("Приложение")
    with pytest.raises(ValueError, match="No matching files"):
        _ = await call(
            "create",
            {
                "original_name": "empty.txt",
                "parts": [{"catalog_id": record.catalog_id, "glob": unique_id + ".missing"}],
            },
        )
    edit: JsonObject = {
        "file_id": first.file_id,
        "expected_checksum": first.checksum,
        "search_text": "10",
        "replacement_text": "15",
    }
    window = ReadFileEnvelope.model_validate(
        await call("read", {"refs": [ref], "budget": 3})
    ).files[0]
    cursor = window.continuation.cursor
    assert cursor
    parts = [
        ReadFileEnvelope.model_validate(await call("read", {"cursors": [cursor]})) for _ in range(2)
    ]
    assert parts[0].files[0].results == parts[1].files[0].results
    other_user = file_caller(
        sandbox_di,
        capability_files_read_request(
            user_id=unique_id,
            file_ids=[first.file_id],
        ),
    )
    with pytest.raises(ValueError, match="cursor"):
        _ = await other_user("read", {"cursors": [cursor]})
    changed = await call("edit", edit)
    assert changed["checksum"] != first.checksum
    with pytest.raises(ValueError, match="changed"):
        _ = await call("read", {"cursors": [cursor]})
    with pytest.raises(ValueError, match="changed"):
        _ = await call("edit", edit)


async def test_nested_image_export_by_reference(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    req = capability_files_read_request(user_id=system_user_id, file_ids=["template"])

    call = file_caller(sandbox_di, req)
    data = pdf_text_and_embedded_image("Images and clauses")
    doc = FileRef.model_validate(
        await call(
            "create",
            {
                "content": b64encode(data).decode("ascii"),
                "content_mode": "base64",
                "original_name": unique_id + ".pdf",
            },
        )
    )
    assert doc.file_id and doc.checksum
    ref: JsonObject = {"file_id": doc.file_id, "checksum": doc.checksum}
    output = ReadFileEnvelope.model_validate(await call("read", {"refs": [ref]})).files[0]
    assert output.success, output.error
    assert "platform-file:" in output.results[0].result
    assert output.nested[0].ref and output.nested[0].ref.checksum == doc.checksum
    result = FileRef.model_validate(
        await call("create", {"parts": ["# Образец", ref], "original_name": unique_id + ".docx"})
    )
    blob = await call("get_bytes", {"file_id": result.file_id})
    encoded = blob["content_base64"]
    assert isinstance(encoded, str)
    with ZipFile(BytesIO(b64decode(encoded))) as archive:
        assert any(item.startswith("word/media/") for item in archive.namelist())
        assert b"Images and clauses" in archive.read("word/document.xml")

    assert result.file_id and result.checksum
    update: JsonObject = {
        "file_id": result.file_id,
        "expected_checksum": result.checksum,
        "content": "# Revised\n\n" + output.results[0].result,
        "content_mode": "markdown",
        "docx_language": "en",
        "docx_image_width_inches": 2,
    }
    updated = FileRef.model_validate(await call("replace", update))
    assert updated.file_id == result.file_id and updated.checksum != result.checksum
    revised = (await call("get_bytes", {"file_id": result.file_id}))["content_base64"]
    assert isinstance(revised, str)
    with ZipFile(BytesIO(b64decode(revised))) as archive:
        document = archive.read("word/document.xml")
        assert b"Revised" in document
        assert b'cx="1828800"' in document  # 2 inches in EMU
        assert b"en-US" in archive.read("word/styles.xml")
    with pytest.raises(ValueError, match="File changed"):
        _ = await call("replace", update)
    with pytest.raises(ValueError, match="docx_image_width_inches"):
        _ = await call("replace", {**update, "docx_image_width_inches": -1})


@pytest.mark.usefixtures("file_reader_billing_service")
async def test_file_model_instructions_reach_vision_and_comparison(
    sandbox_di: SandboxDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_with_queue: Callable[[list[str]], MockLLM],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    require_s3_configured()
    req = capability_files_read_request(user_id=system_user_id, file_ids=["template"])
    call = file_caller(sandbox_di, req)
    scan = await call(
        "create",
        {
            "original_name": unique_id + ".png",
            "content_mode": "base64",
            "content": b64encode(png_with_text(unique_id)).decode(),
        },
    )
    ref: JsonObject = {"file_id": scan["file_id"], "checksum": scan["checksum"]}
    scan_ref = FileRef.model_validate(scan)
    assert scan_ref.file_id
    preview = await build_stored_file_text_preview(
        file_id=scan_ref.file_id, original_name=scan_ref.original_name
    )
    assert preview.page_count == 1 and f"platform-file:{scan_ref.file_id}" in preview.text
    for key in ("persist_assets_namespace", "transcription_company_id"):
        with pytest.raises(ValueError, match=key):
            _ = await call("read", {"refs": [ref], key: "another-tenant"})
    opts: JsonObject = {"image_mode": "ocr", "vision_prompt": "Read the invoice number"}
    _ = mock_llm_with_queue(["Invoice A123"])
    hits = GrepResult.model_validate(
        await call(
            "grep",
            {
                "pattern": "A123",
                "refs": [ref],
                "recognition": opts,
            },
        )
    )
    assert hits.complete and hits.matches[0].file_id == scan["file_id"]
    assert "Read the invoice number" in str(await mock_llm_capture())
    _ = mock_llm_with_queue(["Invoice B456"])
    opts["vision_prompt"] = "Read the second invoice"
    assembled = await call(
        "create",
        {
            "parts": [ref],
            "recognition": opts,
            "original_name": unique_id + ".md",
        },
    )
    text = await call("read", {"file_ids": [assembled["file_id"]]})
    assert "B456" in str(text) and "A123" not in str(text)
    other = await call("create", {"content": "Old invoice", "original_name": unique_id + ".txt"})
    _ = mock_llm_with_queue(["INVOICE_CHANGE"])
    report = await call(
        "compare",
        {
            "left": {"file_id": other["file_id"]},
            "right": {"file_id": assembled["file_id"]},
            "mode": "both",
            "analysis": {"prompt": "Report invoice changes only", "max_output_tokens": 120},
        },
    )
    assert report["changed"] and report["complete"]
    assert "Report invoice changes only" in str(await mock_llm_capture())
    saved = FileRef.model_validate(report["file"])
    assert "INVOICE_CHANGE" in str(await call("read", {"file_ids": [saved.file_id]}))


async def test_search_report_preserves_all_locations_without_returning_text(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    lines = [f"payment PRIVATE_{i}" for i in range(111)]
    name = unique_id + ".txt"
    sessions = [
        file_caller(
            sandbox_di,
            capability_files_read_request(
                user_id=system_user_id, file_ids=["template"], context_id=f"{unique_id}-{i}"
            ),
        )
        for i in range(2)
    ]
    call, other = sessions
    source, neighbor = [
        FileRef.model_validate(
            await session("create", {"original_name": name, "content": body, "content_mode": "raw"})
        )
        for session, body in zip(sessions, ["\n".join(lines), "payment OTHER_PRIVATE"], strict=True)
    ]
    assert source.file_id and source.file_id != neighbor.file_id
    assert source.original_name == neighbor.original_name
    ref: JsonObject = {"file_id": source.file_id, "checksum": source.checksum}
    query: JsonObject = {"refs": [ref], "pattern": "payment", "limit": 1}
    with pytest.raises(PlatformAccessDeniedError):
        _ = await other("grep", query)
    check = await call("grep", {**query, "output": "exists"})
    assert check["exists"] is True and check["searched"] == 1
    assert not check["matches"] and "PRIVATE" not in str(check)
    result = await call("create", {"original_name": unique_id + ".json", "search": query})
    assert "PRIVATE" not in str(result)
    report = FileRef.model_validate(result)
    encoded = (await call("get_bytes", {"file_id": report.file_id}))["content_base64"]
    assert isinstance(encoded, str)
    data = GrepResult.model_validate_json(b64decode(encoded))
    assert data.complete and data.searched == 1
    assert [hit.text for hit in data.matches] == lines
    assert [hit.line for hit in data.matches] == list(range(1, len(lines) + 1))
    assert all(
        hit.ref.file_id == source.file_id and hit.ref.checksum == source.checksum
        for hit in data.matches
    )
    with pytest.raises(PlatformNotFoundError):
        _ = await call("grep", {"refs": [{"file_id": unique_id}], "pattern": "payment"})


async def test_search_spreadsheet_keeps_literal_text_and_reopens_version(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    from openpyxl import load_workbook

    require_s3_configured()
    call = file_caller(
        sandbox_di,
        capability_files_read_request(
            user_id=system_user_id, file_ids=["template"], context_id=unique_id
        ),
    )
    lines = ['=SUM(1,2)&"MARK"', 'MARK | *exact* <text>', 'MARK last']
    source = FileRef.model_validate(
        await call("create", {
            "original_name": "input.txt", "content": "\n".join(lines), "content_mode": "raw",
        })
    )
    query: JsonObject = {"refs": [{"file_id": source.file_id}], "pattern": "MARK", "limit": 1}
    result = await call("create", {"original_name": "matches.xlsx", "search": query})
    assert "MARK" not in str(result)
    stored = await call("get_bytes", {"file_id": result["file_id"]})
    encoded = stored["content_base64"]
    assert isinstance(encoded, str)
    book = load_workbook(BytesIO(b64decode(encoded)))
    sheet = book.active
    assert sheet is not None and sheet.max_row == len(lines) + 1
    assert [cell.value for cell in sheet["F"][1:]] == lines
    assert sheet["F2"].data_type == "s"
    assert [cell.value for cell in sheet["C"][1:]] == ["1", "2", "3"]
    address = sheet["H2"].value
    assert isinstance(address, str)
    ref = FileSelection.model_validate_json(address)
    assert ref.checksum and ref.checksum == source.checksum and ref.file_id == source.file_id
    assert ref.page_start == ref.page_end == 0
    reopened = ReadFileEnvelope.model_validate(
        await call("read", {"refs": [ref.model_dump(mode="json")]})
    )
    assert reopened.success and lines[0] in reopened.files[0].results[0].result


async def test_mixed_read_preserves_order_and_redacts_inaccessible_files(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    call, other = [
        file_caller(
            sandbox_di,
            capability_files_read_request(
                user_id=system_user_id, file_ids=["template"], context_id=f"{unique_id}-{index}"
            ),
        )
        for index in range(2)
    ]
    doc = await call("create", {"original_name": "hello.txt", "content": "hello " * 1200})
    private = await other(
        "create", {"original_name": "confidential-title.txt", "content": "PRIVATE"}
    )
    root = await call(
        "create",
        {
            "original_name": "proof.pdf",
            "content_mode": "base64",
            "content": b64encode(pdf_text_and_embedded_image(unique_id)).decode(),
        },
    )
    child = (
        ReadFileEnvelope.model_validate(await call("read", {"file_ids": [root["file_id"]]}))
        .files[0]
        .nested[0]
        .ref
    )
    assert child
    broken = await call(
        "create",
        {
            "original_name": "incomplete.zip",
            "content_mode": "base64",
            "content": b64encode(b"PK\x03\x04incomplete").decode(),
        },
    )
    result = ReadFileEnvelope.model_validate(
        await call(
            "read",
            {
                "refs": [
                    {"file_id": doc["file_id"]},
                    child.model_dump(mode="json"),
                    {"file_id": private["file_id"]},
                    {"file_id": broken["file_id"]},
                ],
                "budget": 2000,
            },
        )
    )
    assert not result.success and result.files_processed == 4
    text, image, denied, invalid = result.files
    assert text.success and text.continuation.cursor, text.error
    assert image.success and image.kind == "image" and image.ref == child
    assert not denied.success and denied.file_id == private["file_id"] and not denied.file_name
    assert not invalid.success and invalid.file_id == broken["file_id"]
    assert denied.continuation.cursor is None and invalid.continuation.cursor is None
    assert (
        "confidential-title" not in result.model_dump_json()
        and "PRIVATE" not in result.model_dump_json()
    )
    replay = await call("read", {"cursors": [text.continuation.cursor]})
    assert replay["success"] is True


@pytest.mark.timeout(240)
async def test_folder_assembly_and_complete_search_export_without_model(
    sandbox_di: SandboxDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    require_s3_configured()
    req = capability_files_read_request(
        user_id=system_user_id, file_ids=["template"], context_id=unique_id
    )
    call = file_caller(sandbox_di, req)
    sources: list[str] = []
    labels = [f"CLAUSE_{unique_id}_{i:03d}" for i in range(100)]
    for i in reversed(range(len(labels))):
        output = await call(
            "create",
            {
                "original_name": f"{unique_id}-{i:03d}.txt",
                "content_mode": "raw",
                "content": labels[i],
            },
        )
        file = FileRef.model_validate(output)
        assert file.file_id and "CLAUSE_" not in str(output)
        sources.append(file.file_id)
    record = await FileRecord.get(sources[0])
    assert record and record.catalog_id
    selection: JsonObject = {"catalog_id": record.catalog_id, "glob": unique_id + "-*.txt"}
    assembled = await call("create", {"parts": [selection], "original_name": "combined.txt"})
    assert "CLAUSE_" not in str(assembled)
    combined = FileRef.model_validate(assembled)
    assert combined.file_id
    result = await FileRecord.get(combined.file_id)
    assert (
        result and result.source_kind == "flow_session" and result.catalog_id == record.catalog_id
    )
    inputs = require_json_array(result.metadata["inputs"], "inputs")
    assert [require_json_object(item, "input")["file_id"] for item in inputs] == list(
        reversed(sources)
    )
    encoded = (await call("get_bytes", {"file_id": result.file_id}))["content_base64"]
    assert isinstance(encoded, str)
    assert b64decode(encoded).decode() == "\n\n".join(labels)
    query: JsonObject = {**selection, "pattern": "CLAUSE_", "limit": 64}
    first = GrepResult.model_validate(await call("grep", query))
    assert first.next_offset == 64
    last = GrepResult.model_validate(await call("grep", {**query, "offset": first.next_offset}))
    assert last.complete and last.next_offset is None
    report = await call("create", {"search": query, "original_name": "complete.json"})
    assert "CLAUSE_" not in str(report)
    report_data = (await call("get_bytes", {"file_id": report["file_id"]}))["content_base64"]
    assert isinstance(report_data, str)
    exported = GrepResult.model_validate_json(b64decode(report_data))
    assert exported.complete and exported.searched == len(sources)
    assert exported.matches == first.matches + last.matches
    assert sorted(hit.text for hit in exported.matches) == labels
    assert not await mock_llm_capture()


@pytest.mark.usefixtures("file_reader_billing_service")
async def test_read_cursor_and_link_survive_short_budget_in_picture_description(
    sandbox_di: SandboxDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_with_queue: Callable[[list[str]], MockLLM],
) -> None:
    from docx import Document

    from core.files.reader.markdown import file_uri

    require_s3_configured()
    call = file_caller(
        sandbox_di, capability_files_read_request(user_id=system_user_id, file_ids=["template"])
    )
    doc = Document()
    _ = doc.add_paragraph("Before. " * 17)
    _ = doc.add_picture(BytesIO(png_with_text(unique_id)))
    _ = doc.add_paragraph("Final paragraph.")
    buf = BytesIO()
    doc.save(buf)
    saved = await call(
        "create",
        {
            "original_name": unique_id + ".docx",
            "content_mode": "base64",
            "content": b64encode(buf.getvalue()).decode(),
        },
    )
    opts: JsonObject = {"file_ids": [saved["file_id"]], "max_depth": 1, "image_mode": "describe"}
    description = "A long detailed description of the picture. " * 10
    _ = mock_llm_with_queue([description])
    expected = ReadFileEnvelope.model_validate(await call("read", opts)).files[0]
    assert expected.success, expected.error
    content = expected.results[0].result
    ref = expected.nested[0].ref
    assert ref and description.strip() in content and content.endswith("Final paragraph.")
    link = file_uri(ref)
    assert link in content
    budget = content.index(link) + 4
    request: JsonObject = {**opts, "budget": budget}
    chunks: list[str] = []
    saw_minimum = False
    for _ in range(15):
        item = ReadFileEnvelope.model_validate(await call("read", request)).files[0]
        assert item.success, item.error
        chunk = "".join(p.result for p in item.results)
        if "platform-file:" in chunk:
            assert link in chunk and item.nested[0].ref == ref
        chunks.append(chunk)
        position = item.continuation
        if not position.has_more:
            break
        assert position.cursor
        saw_minimum |= bool(position.minimum_budget)
        assert chunk or position.minimum_budget
        request = {
            "cursors": [position.cursor],
            "budget": max(budget, position.minimum_budget or 0),
        }
    assert saw_minimum and "".join(chunks) == content


async def test_exact_changes_and_section_moves(
    sandbox_di: SandboxDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    from core.files.comparison import FileComparisonResult

    require_s3_configured()
    call = file_caller(
        sandbox_di, capability_files_read_request(user_id=system_user_id, file_ids=["template"])
    )
    left = """1. Оплата
Заказчик не авансирует работы.
Цена 100 USD.
Ставка 0,1 процента.
Взыскание по заявлению.
2. Доставка
За счёт продавца.
3. Вручение
Под подпись.
4. Претензии
В письменной форме."""
    right = """1. Оплата
Заказчик авансирует работы.
Цена 100 EUR.
Ставка 1 процента.
3. Вручение
Под подпись.
4. Претензии
В письменной форме.
5. Доставка
За счёт продавца."""
    refs: list[JsonObject] = []
    for index, text in enumerate([left, right]):
        item = await call("create", {
            "original_name": f"{unique_id}-{index}.txt", "content": text, "content_mode": "raw",
        })
        refs.append({"file_id": item["file_id"], "checksum": item["checksum"]})
    result = FileComparisonResult.model_validate(
        await call("compare", {"left": refs[0], "right": refs[1]})
    )
    assert result.complete and result.changed and result.moved_sections == 1
    raw = (await call("get_bytes", {"file_id": result.file.file_id}))["content_base64"]
    assert isinstance(raw, str)
    lines = b64decode(raw).decode().splitlines()
    assert "§ 2 (строка 6) → § 5 (строка 9)" in lines
    assert all("-" + line in lines for line in left.splitlines()[1:6])
    assert all("+" + line in lines for line in right.splitlines()[1:4])
    assert "+5. Доставка" in lines
    assert not await mock_llm_capture()


async def test_nested_archive_comparison_preserves_picture_address(
    sandbox_di: SandboxDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    import pymupdf

    from core.files.comparison import FileComparisonResult

    require_s3_configured()
    call = file_caller(
        sandbox_di, capability_files_read_request(user_id=system_user_id, file_ids=["template"])
    )

    def wrap(name: str, payload: bytes) -> bytes:
        buf = BytesIO()
        with ZipFile(buf, "w") as archive:
            archive.writestr(name, payload)
        return buf.getvalue()

    refs: list[JsonObject] = []
    for marker in ("original", "revised"):
        with pymupdf.open() as doc:
            page = doc.new_page()
            _ = page.insert_text((36, 36), "The text layer of this agreement stays identical in both copies.")
            _ = page.insert_image(pymupdf.Rect(36, 70, 210, 120), stream=png_with_text(marker))
            payload = wrap("data/proof.zip", wrap("annex/report.pdf", doc.tobytes()))
        item = await call("create", {
            "original_name": f"{unique_id}-{marker}.zip",
            "content_mode": "base64", "content": b64encode(payload).decode(),
        })
        refs.append({"file_id": item["file_id"], "checksum": item["checksum"]})

    async def compare(right: JsonObject) -> FileComparisonResult:
        return FileComparisonResult.model_validate(await call("compare", {
            "left": refs[0], "right": right, "archive_depth": 2,
        }))

    same = await compare(refs[0])
    assert same.image_bytes_changed is False and not same.changed
    different = await compare(refs[1])
    assert different.image_bytes_changed and different.changed and different.source_bytes_changed
    assert different.text_available_on_both_sides and not different.complete
    raw = (await call("get_bytes", {"file_id": different.file.file_id}))["content_base64"]
    assert isinstance(raw, str)
    report = b64decode(raw).decode()
    assert "Смысл изменений без распознавания неизвестен" in report
    for prefix in ("+", "-"):
        assert any(
            line.startswith(prefix + "data/proof.zip/annex/report.pdf (entry-0/entry-0)")
            and "sha256=" in line and "p0_" in line
            for line in report.splitlines()
        )
    assert not await mock_llm_capture()


async def test_comparison_distinguishes_bytes_images_and_review_layers(
    sandbox_di: SandboxDi,
    system_user_id: str,
    unique_id: str,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    from docx import Document

    from core.files.comparison import FileComparisonResult
    from core.files.reader.markdown import file_uri

    require_s3_configured()
    call = file_caller(
        sandbox_di, capability_files_read_request(user_id=system_user_id, file_ids=["template"])
    )

    async def compare_pair(payloads: list[bytes], suffix: str) -> FileComparisonResult:
        refs: list[JsonObject] = []
        for index, data in enumerate(payloads):
            item = await call(
                "create",
                {
                    "original_name": f"{unique_id}-{index}.{suffix}",
                    "content_mode": "base64",
                    "content": b64encode(data).decode(),
                },
            )
            refs.append({"file_id": item["file_id"], "checksum": item["checksum"]})
        result = FileComparisonResult.model_validate(
            await call("compare", {"left": refs[0], "right": refs[1], "mode": "both"})
        )
        raw = (await call("get_bytes", {"file_id": result.file.file_id}))["content_base64"]
        assert isinstance(raw, str)
        report = b64decode(raw).decode()
        assert file_uri(result.left) in report and file_uri(result.right) in report
        assert "Сравнение неполное" in report
        assert result.source_bytes_changed and not result.complete
        return result

    pictures = await compare_pair([png_with_text("one"), png_with_text("two")], "png")
    assert (
        pictures.image_bytes_changed
        and pictures.changed
        and not pictures.text_available_on_both_sides
    )
    versions = []
    for comment in ("Confirm the amount", "Reject the amount"):
        doc = Document()
        p = doc.add_paragraph("Payment is due within thirty days from delivery.")
        _ = doc.add_comment(p.runs[0], text=comment, author="Editor")
        stream = BytesIO()
        doc.save(stream)
        versions.append(stream.getvalue())
    documents = await compare_pair(versions, "docx")
    assert not documents.changed and documents.text_available_on_both_sides
    assert any("комментари" in note for note in documents.warnings)
    assert not await mock_llm_capture()


@pytest.mark.timeout(480)
async def test_catalog_search_beyond_one_thousand_candidates(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    req = capability_files_read_request(
        user_id=system_user_id, file_ids=["template"], context_id=unique_id
    )
    call = file_caller(sandbox_di, req)
    target = FileRef.model_validate(
        await call("create", {"original_name": "last-hit.txt", "content": "needle"})
    )
    assert target.file_id
    record = await FileRecord.get(target.file_id)
    assert record and record.catalog_id
    for i in range(1000):
        _ = await call("create", {"original_name": f"item-{i:04d}.md", "content": f"item {i}"})
    candidates = [
        item.file_id
        async for item in FileRecord.iter_alive(
            req.context.company_id, catalog_id=record.catalog_id
        )
    ]
    assert candidates.index(target.file_id) >= 1000
    # A character class keeps the database query broad, so the ACL-aware iterator
    # must exhaust all pages before applying the final path filter.
    result = GrepResult.model_validate(
        await call(
            "grep",
            {
                "catalog_id": record.catalog_id,
                "pattern": "needle",
                "glob": "*.[t]xt",
            },
        )
    )
    assert result.complete and [hit.file_id for hit in result.matches] == [target.file_id]


async def test_template_and_comparison_stay_in_the_originating_documents_session(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    from docx import Document

    require_s3_configured()
    req = capability_files_read_request(
        user_id=system_user_id, file_ids=["template"], context_id=unique_id
    )
    call = file_caller(sandbox_di, req)
    doc = Document()
    _ = doc.add_paragraph("A term of {{ days }} calendar days is allowed.")
    stream = BytesIO()
    doc.save(stream)
    template = await call(
        "create",
        {
            "original_name": "template.docx",
            "content_mode": "base64",
            "content": b64encode(stream.getvalue()).decode(),
        },
    )
    filled = await call(
        "fill_docx_template",
        {
            "file_id": template["file_id"],
            "variables": {"days": 19},
            "strict": True,
            "output_original_name": "final.docx",
        },
    )
    compare = await call(
        "compare",
        {"left": {"file_id": template["file_id"]}, "right": {"file_id": filled["file_id"]}},
    )
    output = require_json_object(compare["file"], "output")
    catalogs: set[str] = set()
    for item in (template, filled, output):
        ref = FileRef.model_validate(item)
        assert ref.file_id
        record = await FileRecord.get(ref.file_id)
        assert record and record.catalog_id and not record.is_public and not record.expires_at
        assert record.source_kind == "flow_session"
        assert (
            require_json_object(record.metadata["source_ref"], "source")["session_id"]
            == req.context.session_id
        )
        catalogs.add(record.catalog_id)
        if item is not template:
            sources = require_json_array(record.metadata["inputs"], "sources")
            assert require_json_object(sources[0], "input")["file_id"] == template["file_id"]
        content = ReadFileEnvelope.model_validate(
            await call("read", {"file_ids": [ref.file_id]})
        ).files[0]
        assert content.success
        if item is not template:
            assert "19 calendar days" in content.results[0].result
    assert len(catalogs) == 1


async def test_embedded_picture_in_permanent_word_survives_session_purge(
    sandbox_di: SandboxDi, frontend_di: FrontendDi, system_user_id: str, unique_id: str
) -> None:
    from datetime import UTC, datetime, timedelta

    from core.config import get_settings
    from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
    from core.files.purge import FilePurgeService
    from core.files.reader.markdown import file_uri
    from core.files.reader.models import FileSelection
    from core.files.retention import FileRetentionKind, FileRetentionSpec

    require_s3_configured()
    req = capability_files_read_request(
        user_id=system_user_id, file_ids=["template"], context_id=unique_id
    )
    call = file_caller(sandbox_di, req)
    source = FileCreateSpec(
        source_kind=FileSourceKind.FLOW_SESSION,
        source_ref=FileSourceRef(flow_id=req.context.flow_id, session_id=req.context.session_id),
        retention=FileRetentionSpec(kind=FileRetentionKind.FLOW_SESSION),
    )
    image = png_with_text(unique_id)
    originals = [
        await frontend_di.files_service.create(
            source, data, original_name=name, content_type="image/png"
        )
        for name, data in [("diagram.png", image), ("unused.png", png_with_text("other"))]
    ]
    used, unused = originals
    link = file_uri(FileSelection(file_id=used.file_id, checksum=used.checksum))
    saved = FileRef.model_validate(
        await call(
            "create",
            {
                "original_name": "report.docx",
                "content": f"Before\n\n![Diagram]({link})\n\nAfter",
                "content_mode": "markdown",
            },
        )
    )
    assert saved.file_id
    record = await FileRecord.get(saved.file_id)
    assert record and record.catalog_id == used.catalog_id and not record.is_public
    assert record.retention_kind == FileRetentionKind.PERMANENT and record.expires_at is None
    for original in originals:
        assert original.expires_at
        _ = await FileRecord.set(
            original.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(minutes=10)})
        )
    purge = FilePurgeService(get_settings().files)
    for _ in range(300):
        _ = await purge.purge_expired_batch()
        if (
            await FileRecord.get(unused.file_id) is None
            and await FileRecord.get(used.file_id) is None
        ):
            break
    else:
        pytest.fail("Session originals were not purged")
    raw = (await call("get_bytes", {"file_id": saved.file_id}))["content_base64"]
    assert isinstance(raw, str)
    with ZipFile(BytesIO(b64decode(raw))) as archive:
        assert archive.read("word/media/image1.png") == image
    restored = ReadFileEnvelope.model_validate(
        await call("read", {"file_ids": [saved.file_id]})
    ).files[0]
    assert restored.success and restored.nested[0].ref
    assert restored.nested[0].ref.file_id == saved.file_id
    reopened = ReadFileEnvelope.model_validate(
        await call("read", {"refs": [restored.nested[0].ref.model_dump(mode="json")]})
    ).files[0]
    assert reopened.success and reopened.kind == "image"


async def test_export_one_comparison_from_word_and_pdf(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    from bs4 import BeautifulSoup

    require_s3_configured()
    call = file_caller(
        sandbox_di,
        capability_files_read_request(
            user_id=system_user_id, file_ids=["template"], context_id=unique_id
        ),
    )
    sources: list[JsonObject] = []
    for suffix, days in (("docx", 10), ("pdf", 30)):
        item = await call("create", {
            "original_name": f"terms.{suffix}", "content_mode": "markdown",
            "content": f"Payment is due within {days} business days after delivery.",
        })
        sources.append({"file_id": item["file_id"], "checksum": item["checksum"]})
    report = await call("compare", {
        "left": sources[0], "right": sources[1], "original_name": "report.md",
    })
    assert report["changed"] and report["complete"]
    snapshot = FileRef.model_validate(report["file"])
    exports: list[str] = []
    for extension in ("txt", "html"):
        result = await call("create", {
            "original_name": f"report.{extension}",
            "parts": [{"file_id": snapshot.file_id, "checksum": snapshot.checksum}],
        })
        encoded = (await call("get_bytes", {"file_id": result["file_id"]}))["content_base64"]
        assert isinstance(encoded, str)
        exports.append(b64decode(encoded).decode())
    txt, html = exports
    code = BeautifulSoup(html, "html.parser").find("code")
    assert code is not None and code.get_text() == "".join(txt.splitlines(keepends=True)[1:-1])
    assert "-Payment is due within 10" in txt and "+Payment is due within 30" in txt
    for source in sources:
        assert str(source["file_id"]) in txt and str(source["checksum"]) in txt


async def test_word_and_unreadable_signature_scan_are_incomplete(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    import pymupdf

    require_s3_configured()
    call = file_caller(
        sandbox_di,
        capability_files_read_request(
            user_id=system_user_id, file_ids=["template"], context_id=unique_id
        ),
    )
    word = await call("create", {
        "original_name": "contract.docx", "content_mode": "markdown",
        "content": "Signature of the authorized representative",
    })
    with pymupdf.open() as doc:
        page = doc.new_page()
        _ = page.insert_image(pymupdf.Rect(50, 50, 130, 80), stream=png_with_text("Sig. ..."))
        scan = await call("create", {
            "original_name": "scan.pdf", "content_mode": "base64",
            "content": b64encode(doc.tobytes()).decode(),
        })
    report = await call("compare", {
        "left": {"file_id": word["file_id"]}, "right": {"file_id": scan["file_id"]},
    })
    assert not report["complete"] and not report["text_available_on_both_sides"]
    assert report["warnings"]
    encoded = (await call("get_bytes", {"file_id": FileRef.model_validate(report["file"]).file_id}))["content_base64"]
    assert isinstance(encoded, str)
    body = b64decode(encoded).decode()
    assert "Сравнение неполное" in body and "Смысловое совпадение не установлено" in body
    assert "подлинн" not in body and "нет различий" not in body.lower()


async def test_table_and_archive_cursors_resume_separately(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str
) -> None:
    require_s3_configured()
    call = file_caller(
        sandbox_di,
        capability_files_read_request(
            user_id=system_user_id, file_ids=["template"], context_id=unique_id
        ),
    )
    table = await call("create", {
        "original_name": "table.docx", "content_mode": "markdown",
        "content": "| Term | Days |\n|---|---|\n" + "\n".join(
            f"| Condition {i} | {i} |" for i in range(30)
        ),
    })
    payload = BytesIO()
    with ZipFile(payload, "w") as archive:
        for i in range(8):
            archive.writestr(f"Item-{i}.txt", f"Original {i}")
    bundle = await call("create", {
        "original_name": "bundle.zip", "content_mode": "base64",
        "content": b64encode(payload.getvalue()).decode(),
    })
    ids: JsonObject = {"file_ids": [table["file_id"], bundle["file_id"]]}
    full = ReadFileEnvelope.model_validate(await call("read", ids))
    partial = ReadFileEnvelope.model_validate(await call("read", {**ids, "budget": 560}))
    assert partial.success and partial.result_chars_returned <= 560
    assert len(partial.files) == 2
    assert "Condition" in str(partial.files[0].results) and "Item-" in str(partial.files[1].results)
    for index in (1, 0):
        item = partial.files[index]
        assert not item.complete
        restored = "".join(page.result for page in item.results)
        for _ in range(20):
            cursor = item.continuation.cursor
            assert cursor
            batch = ReadFileEnvelope.model_validate(await call("read", {"cursors": [cursor]}))
            assert batch.success and batch.files_processed == 1 and len(batch.files) == 1
            assert batch.names == [full.names[index]]
            item = batch.files[0]
            restored += "".join(page.result for page in item.results)
            if item.complete:
                break
        assert item.complete
        assert restored == "".join(page.result for page in full.files[index].results)


async def test_no_models_on_native_and_scanned_sources(
    sandbox_di: SandboxDi, system_user_id: str, unique_id: str,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    from core.models.billing_models import UsageRecord
    from tests.core.files.golden.bytes import pdf_printed_page

    require_s3_configured()
    req = capability_files_read_request(
        user_id=system_user_id, file_ids=["template"], context_id=unique_id
    )
    call = file_caller(sandbox_di, req)
    native = await call("create", {"original_name": "native.txt", "content": "Native invoice"})
    scan = await call("create", {
        "original_name": "image.pdf", "content_mode": "base64",
        "content": b64encode(pdf_printed_page("PRIVATE SCAN")).decode(),
    })
    options: JsonObject = {"file_ids": [native["file_id"], scan["file_id"]], "allow_models": False}
    batch = ReadFileEnvelope.model_validate(await call("read", options))
    text, picture = batch.files
    assert text.status == "complete" and text.results[0].result == "Native invoice"
    assert picture.status == "partial" and not picture.coverage.tree_complete and picture.warnings
    assert picture.nested[0].ref and "PRIVATE SCAN" not in picture.model_dump_json()
    for conflict in [
        {"image_mode": "ocr"}, {"forced_lane": "vision"}, {"page_summarizations": True},
        {"nested_mode": "parts"},
    ]:
        with pytest.raises(ValueError, match="allow_models"):
            _ = await call("read", {**options, **conflict})
    allowed = ReadFileEnvelope.model_validate(
        await call("read", {"file_ids": [native["file_id"]], "budget": 3})
    )
    cursor = allowed.files[0].continuation.cursor
    assert cursor
    with pytest.raises(ValueError, match="allow_models"):
        _ = await call("read", {"cursors": [cursor], "allow_models": False})
    assert not await mock_llm_capture()
    assert await UsageRecord.objects.filter(session_id=req.context.session_id).count() == 0


async def test_private_session_denies_other_users_and_tenants_across_file_operations(
    sandbox_di: SandboxDi, system_user_id: str, system_user2_id: str,
    auth_token_company2: str, unique_id: str,
) -> None:
    from pydantic import ValidationError

    from core.utils.tokens import get_token_service

    require_s3_configured()
    external = get_token_service().validate_token(auth_token_company2)
    assert external
    owner = file_caller(
        sandbox_di,
        capability_files_read_request(
            user_id=system_user_id, file_ids=["template"], context_id=unique_id
        ),
    )
    name = f"agreement-{unique_id}.txt"
    content = f"Disputed invoice {unique_id}"
    source = FileRef.model_validate(await owner("create", {"original_name": name, "content": content}))
    assert source.file_id and not source.is_public
    record = await FileRecord.get(source.file_id)
    assert record and record.catalog_id
    selection: JsonObject = {"file_id": source.file_id, "checksum": source.checksum}
    part = ReadFileEnvelope.model_validate(await owner("read", {"refs": [selection], "budget": 3}))
    cursor = part.files[0].continuation.cursor
    assert cursor
    for user_id, company_id, session in [
        (system_user2_id, "system", unique_id + "-neighbor"),
        (external.user_id, "company2", unique_id),
    ]:
        peer = file_caller(
            sandbox_di,
            capability_files_read_request(
                user_id=user_id, company_id=company_id, file_ids=[source.file_id], context_id=session
            ),
        )
        for operation, params in [
            ("list", {"name": name}), ("glob", {"pattern": name}),
            ("grep", {"name": name, "pattern": unique_id}),
        ]:
            result = await peer(operation, params)
            assert source.file_id not in str(result) and name not in str(result) and content not in str(result)
        for operation, params in [
            ("get_bytes", {"file_id": source.file_id}),
            ("get_metadata", {"file_id": source.file_id}),
            ("read", {"refs": [selection]}),
            ("read", {"refs": [selection], "mode": "overview"}),
            ("grep", {"refs": [selection], "pattern": unique_id}),
            ("create", {"original_name": "copy.txt", "parts": [selection]}),
        ]:
            with pytest.raises(PlatformAccessDeniedError) as denied:
                _ = await peer(operation, params)
            assert name not in str(denied.value) and content not in str(denied.value)
        with pytest.raises(ValueError, match="Unknown or expired read cursor"):
            _ = await peer("read", {"cursors": [cursor]})
        with pytest.raises(ValidationError, match="extra_forbidden"):
            _ = await peer("create", {
                "catalog_id": record.catalog_id, "original_name": name, "content": "attempt",
            })
    assert (await owner("read", {"cursors": [cursor]}))["success"]
    assert (await owner("get_metadata", {"file_id": source.file_id}))["checksum"] == source.checksum
