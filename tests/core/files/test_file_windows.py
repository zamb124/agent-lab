"""Regression tests for page boundaries, versions and metadata-only reads."""

from io import BytesIO
from pathlib import Path
from time import gmtime, strftime
from zipfile import ZipFile

import pytest
from docx import Document
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas

from core.config import get_settings
from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import FileRef
from core.files.reader import FileReader, ReadFileArgs
from core.files.reader.archive import office_units
from core.files.reader.engine import read_files_to_envelope
from core.files.reader.exceptions import FileReadError
from core.files.reader.extract_cache import extract_cache_key
from core.files.reader.render import render_file_result
from core.files.selection import FileSelection
from tests.core.files.golden.bytes import pptx_two_slides_table_png
from tests.fixtures.audio_bytes import minimal_wav_silence


@pytest.mark.parametrize("ext", ["txt", "docx"])
async def test_resume_inside_page_restores_both_complete_versions(ext: str, unique_id: str) -> None:
    reader = FileReader()
    for days in [10, 90]:
        lines = [
            f"{i}. Стороны обязуются соблюдать порядок уведомления о доставке товара по договору."
            for i in range(1, 1801)
        ]
        lines[599] = f"600. Срок уведомления о доставке товара по договору составляет {days} дней."
        lines.append(f"Приложение. Оплата в течение {days} дней после приёмки.")
        if ext == "txt":
            raw = "\n".join(lines).encode()
        else:
            doc = Document()
            for line in lines:
                _ = doc.add_paragraph(line)
            out = BytesIO()
            doc.save(out)
            raw = out.getvalue()
        extract = await reader.read(raw, ReadFileArgs(), file_id=unique_id, file_name=f"test.{ext}")
        full = await render_file_result(
            extract, ReadFileArgs(), tool_name="read_file", budget=1_000_000
        )
        assert full.page_layout.kind == "virtual"
        assert full.page_layout.page_size > 0
        expected = "".join(r.result for r in full.results)
        assert f"составляет {days} дней" in expected
        assert f"в течение {days} дней" in expected
        restored: list[str] = []
        args = ReadFileArgs()
        for budget in [1, 7, 9, 49999, 50000, 50000, 50000]:
            window = await render_file_result(extract, args, tool_name="read_file", budget=budget)
            assert window.page_layout == full.page_layout
            assert sum(r.span_chars for r in window.results) <= budget
            restored.extend(r.result for r in window.results)
            if window.complete:
                break
            c = window.continuation
            assert c.has_more
            assert (c.next_page_start, c.next_offset) > (args.page_start, args.page_offset)
            args = ReadFileArgs(page_start=c.next_page_start, page_offset=c.next_offset)
        assert window.complete
        assert "".join(restored) == expected


def test_cache_is_bound_to_content_version() -> None:
    from core.context import get_context, reset_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company, User

    prior = get_context()
    ctx = Context(
        user=User(user_id="owner", name="Owner"),
        active_company=Company(company_id="company-a", name="A"),
        channel="test",
    )
    token = set_context(ctx)
    try:
        key = extract_cache_key(file_id="a", checksum="v1")
        assert key
        assert key != extract_cache_key(file_id="a", checksum="v2")
        assert extract_cache_key(file_id=None, checksum="v1") is None
        other = set_context(
            ctx.model_copy(update={"active_company": Company(company_id="company-b", name="B")})
        )
        try:
            assert key != extract_cache_key(file_id="a", checksum="v1")
        finally:
            reset_context(other)
    finally:
        reset_context(token)
    assert get_context() is prior
    assert extract_cache_key(file_id="a", checksum=None) is None


async def test_pdf_overview_and_zero_budget(tmp_path: Path) -> None:
    path = tmp_path / "policy.pdf"
    doc = Canvas(str(path))
    for i in range(248):
        doc.drawString(10, 100, f"Secret header page {i + 1}")
        doc.showPage()
    doc.save()
    ref = FileRef(
        original_name=path.name,
        url=str(path),
        file_size=path.stat().st_size,
        content_type="application/pdf",
    )
    for budget in [0, 17, 600]:
        env = await read_files_to_envelope(
            [ref], ReadFileArgs(budget=budget, mode="overview"), tool_name="read_file"
        )
        f = env.files[0]
        assert f.success and f.complete and not f.pages_read
        assert f.page_layout.pages_total == 248
        assert f.coverage.scope_complete and not f.coverage.tree_complete
        assert env.result_chars_returned <= budget
        assert "Secret" not in env.model_dump_json()
    content = await read_files_to_envelope(
        [ref], ReadFileArgs(page_start=41, page_end=44), tool_name="read_file"
    )
    assert content.files[0].success, content.files[0].error
    assert content.files[0].pages_read == [41, 42, 43, 44]
    assert content.files[0].status == "complete" and content.files[0].coverage.scope_complete
    assert not content.files[0].coverage.tree_complete
    assert "42" in content.files[0].results[0].result


def test_selection_conflicts() -> None:
    with pytest.raises(ValueError, match="page_end"):
        _ = FileSelection(file_id="doc", page_start=4, page_end=2)
    with pytest.raises(ValueError, match="cursors"):
        _ = ReadFileArgs(cursors=["opaque"], page_start=1)


@pytest.mark.parametrize(("suffix", "unit"), [(".pptx", "slide"), (".xlsx", "sheet")])
async def test_office_overview_preserves_physical_index(
    tmp_path: Path, suffix: str, unit: str
) -> None:
    path = tmp_path / ("windows" + suffix)
    if suffix == ".xlsx":
        workbook = Workbook()
        workbook.create_sheet("Стоимость")["A1"] = "Payment details"
        workbook.save(path)
    else:
        _ = path.write_bytes(pptx_two_slides_table_png("windows"))
    ref = FileRef(
        original_name=path.name,
        url=str(path),
        file_size=path.stat().st_size,
        content_type="application/octet-stream",
    )
    preview = (
        await read_files_to_envelope(
            [ref], ReadFileArgs(mode="overview", budget=0), tool_name="read_file"
        )
    ).files[0]
    assert preview.success, preview.error
    assert preview.page_layout.unit == unit and preview.page_layout.pages_total == 2
    assert not preview.pages_read and not preview.results
    window = (
        await read_files_to_envelope(
            [ref], ReadFileArgs(page_start=1, page_end=1), tool_name="read_file"
        )
    ).files[0]
    assert window.success, window.error
    assert window.pages_read == [1] and window.page_layout == preview.page_layout
    if suffix == ".xlsx":
        assert "Payment details" in window.results[0].result
    else:
        assert "Slide two" in window.results[0].result and "Slide one" not in window.results[0].result


@pytest.mark.parametrize(
    "index",
    [
        b'<!DOCTYPE x [<!ENTITY a "a">]><workbook/>',
        b'<workbook><sheets><sheet name="x"/><sheet name="x"/></sheets></workbook>',
        b"<workbook><sheets><sheet/></sheets></workbook>",
        b"<workbook>",
    ],
)
def test_office_index_rejects_ambiguous_documents(index: bytes) -> None:
    buf = BytesIO()
    with ZipFile(buf, "w") as package:
        package.writestr("xl/workbook.xml", index)
    with pytest.raises(FileReadError):
        _ = office_units(buf.getvalue(), ".xlsx")


def _numbered_pdf(pages: int) -> bytes:
    buf = BytesIO()
    writer = Canvas(buf)
    for index in range(pages):
        writer.drawString(
            20,
            500,
            f"Only this page {index + 1:04d} contains the requested clause and its unique total.",
        )
        writer.showPage()
    writer.save()
    return buf.getvalue()


def _local_file(path: Path, data: bytes) -> FileRef:
    path.write_bytes(data)
    return FileRef(
        file_id=path.stem,
        original_name=path.name,
        url=str(path),
        content_type="application/octet-stream",
        file_size=len(data),
        checksum=compute_content_checksum_sha256(data),
    )


async def test_pdf_direct_first_middle_and_last(tmp_path: Path) -> None:
    root = _local_file(tmp_path / "range.pdf", _numbered_pdf(248))
    for index in (0, 41, 247):
        window = (
            await read_files_to_envelope(
                [root], ReadFileArgs(page_start=index, page_end=index), tool_name="read_file"
            )
        ).files[0]
        assert window.pages_read == [index] and window.pages_total == 248
        assert (
            window.results[0].result.strip()
            == f"Only this page {index + 1:04d} contains the requested clause and its unique total."
        )
        assert len(window.results) == 1 and window.coverage.scope_complete


async def test_pdf_resume_through_page_43_without_leaving_range(tmp_path: Path) -> None:
    root = _local_file(tmp_path / "range.pdf", _numbered_pdf(48))
    args = ReadFileArgs(page_start=41, page_end=44, budget=90)
    page_texts: dict[int, str] = {}
    for _ in range(6):
        current = (await read_files_to_envelope([root], args, tool_name="read_file")).files[0]
        assert current.success, current.error
        if not page_texts:
            assert current.continuation.next_page_start == 42
            assert current.continuation.next_offset > 0
        for page in current.results:
            page_texts[page.page] = page_texts.get(page.page, "") + page.result
        if current.coverage.scope_complete:
            break
        args = ReadFileArgs(
            page_start=current.continuation.next_page_start,
            page_end=44,
            page_offset=current.continuation.next_offset,
            budget=90,
        )
    else:
        pytest.fail("Read cursor did not finish the requested range")
    # The document has later pages, but the requested interval is finished.
    assert current.coverage.scope_complete and not current.truncated
    assert current.continuation.cursor is None and not current.continuation.next_actions
    assert {p: text.strip() for p, text in page_texts.items()} == {
        p: f"Only this page {p + 1:04d} contains the requested clause and its unique total."
        for p in range(41, 45)
    }


async def test_pdf_open_end_outside_and_clamped(tmp_path: Path) -> None:
    root = _local_file(tmp_path / "range.pdf", _numbered_pdf(4))
    with pytest.raises(ValueError):
        _ = ReadFileArgs(page_start=3, page_end=1)
    for end in (-1, 20):
        item = (
            await read_files_to_envelope(
                [root], ReadFileArgs(page_start=2, page_end=end), tool_name="read_file"
            )
        ).files[0]
        assert item.pages_read == [2, 3] and item.coverage.scope_complete
        if end == 20:
            assert any("limited" in warning for warning in item.warnings)
    outside = (
        await read_files_to_envelope([root], ReadFileArgs(page_start=10), tool_name="read_file")
    ).files[0]
    assert not outside.results and not outside.coverage.scope_complete
    assert outside.stop_reason.value == "out_of_range"


async def test_nested_page_coordinate_independent_of_archive_position(tmp_path: Path) -> None:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("first.txt", "first")
        archive.writestr("contract.pdf", _numbered_pdf(50))
        archive.writestr("last.txt", "last")
    root = _local_file(tmp_path / "packet.zip", data.getvalue())
    first = (
        await read_files_to_envelope([root], ReadFileArgs(budget=3), tool_name="read_file")
    ).files[0]
    assert first.continuation.has_more
    assert root.file_id
    chosen = FileSelection(
        file_id=root.file_id, checksum=root.checksum, path=["entry-1"], page_start=41, page_end=41
    )
    child = (
        await read_files_to_envelope([root], ReadFileArgs(refs=[chosen]), tool_name="read_file")
    ).files[0]
    assert (
        child.page_layout.unit == "page"
        and child.pages_read == [41]
        and "0042" in child.results[0].result
    )
    resumed = (
        await read_files_to_envelope(
            [root],
            ReadFileArgs(
                page_start=first.continuation.next_page_start,
                page_offset=first.continuation.next_offset,
            ),
            tool_name="read_file",
        )
    ).files[0]
    assert resumed.page_layout.unit == "entry" and "last.txt" in resumed.results[-1].result


async def test_independent_file_windows_in_small_budget(tmp_path: Path) -> None:
    roots = [
        _local_file(tmp_path / f"{name}.pdf", _numbered_pdf(count))
        for name, count in [("short", 3), ("long", 49)]
    ]
    refs: list[FileSelection] = []
    for root, page in zip(roots, [0, 41], strict=True):
        assert root.file_id
        refs.append(
            FileSelection(
                file_id=root.file_id, checksum=root.checksum, page_start=page, page_end=page + 1
            )
        )
    batch = await read_files_to_envelope(
        roots, ReadFileArgs(refs=refs, budget=60), tool_name="read_file"
    )
    assert batch.result_chars_returned <= 60 and len(batch.files) == 2
    for target, root, selection, total in zip(batch.files, roots, refs, [3, 49], strict=True):
        assert target.success and target.ref == selection
        assert target.continuation.file_id == root.file_id and target.continuation.has_more
        assert target.page_layout.pages_total == total
        assert target.continuation.next_page_start == selection.page_start
        assert target.continuation.next_offset > 0
        assert f"{selection.page_start + 1:04d}" in target.results[0].result


async def test_unknown_overview_and_stale_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "long.txt"
    root = _local_file(path, b"secret material" * 4000)
    preview = (
        await read_files_to_envelope([root], ReadFileArgs(mode="overview"), tool_name="read_file")
    ).files[0]
    assert preview.ref and preview.ref.checksum == root.checksum
    assert preview.pages_total is None and preview.page_layout.pages_total is None
    assert "secret material" not in preview.model_dump_json() and preview.warnings
    full = (
        await read_files_to_envelope(
            [root], ReadFileArgs(refs=[preview.ref]), tool_name="read_file"
        )
    ).files[0]
    assert full.pages_total and full.pages_total > 1 and "secret material" in full.results[0].result
    updated = _local_file(path, b"different contents")
    stale = (
        await read_files_to_envelope(
            [updated], ReadFileArgs(refs=[preview.ref]), tool_name="read_file"
        )
    ).files[0]
    assert not stale.success and not stale.results
    with pytest.raises(ValueError):
        _ = ReadFileArgs(cursors=["x"], page_end=3)


async def test_file_link_is_not_split_and_small_budget_preserves_offset(tmp_path: Path) -> None:
    link = "![Схема](platform-file:figure?checksum=abc&path=entry-1)"
    text = "start " + link + " middle " + link + " end"
    root = _local_file(tmp_path / "caption.md", text.encode())
    restored = ""
    args = ReadFileArgs(budget=8)
    for _ in range(24):
        current = (await read_files_to_envelope([root], args, tool_name="read_file")).files[0]
        partial = "".join(item.result for item in current.results)
        if "platform-file:" in partial:
            assert link in partial
        restored += partial
        c = current.continuation
        if not c.has_more:
            break
        assert c.next_offset == len(restored)
        if c.minimum_budget:
            assert c.minimum_budget == len(link)
            stalled = (
                await read_files_to_envelope(
                    [root], ReadFileArgs(page_offset=c.next_offset, budget=1), tool_name="read_file"
                )
            ).files[0]
            assert not stalled.results and stalled.continuation.minimum_budget == len(link)
            assert stalled.continuation.next_offset == c.next_offset
        args = ReadFileArgs(page_offset=c.next_offset, budget=c.minimum_budget or 8)
    assert restored == text


async def test_audio_window_timecode_matches_source(tmp_path: Path, unique_id: str) -> None:
    step = get_settings().media_transcriber.chunk_duration_seconds
    path = tmp_path / "pause.wav"
    _ = path.write_bytes(minimal_wav_silence(duration_sec=step + 1, sample_rate=8000))
    ref = FileRef(
        original_name=path.name, url=str(path), content_type="audio/wav", file_size=path.stat().st_size,
    )
    preview = (await read_files_to_envelope(
        [ref], ReadFileArgs(mode="overview", budget=0, allow_models=False), tool_name="read_file",
    )).files[0]
    assert preview.success and not preview.results
    assert preview.page_layout.unit == "segment" and preview.page_layout.count == 2
    assert preview.page_layout.duration_ms == (step + 1) * 1000
    assert preview.page_layout.segment_ms == step * 1000
    window = (await read_files_to_envelope(
        [ref], ReadFileArgs(page_start=1, page_end=1, transcription_company_id=f"tier-{unique_id}"),
        tool_name="read_file",
    )).files[0]
    assert window.success, window.error
    assert window.page_layout == preview.page_layout and window.pages_read == [1]
    segment, = window.results
    stamps = [strftime("%H:%M:%S.000", gmtime(seconds)) for seconds in (step, step + 1)]
    assert segment.label == " – ".join(stamps)
    assert segment.label in segment.result and "Речь" in segment.result
