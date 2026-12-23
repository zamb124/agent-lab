"""Контракт read_file на реальном корпусе unstructured/example-docs без моков.

Проверяется детерминированный конвейер:
  FileReader.read(ReadFileArgs) -> FileExtract -> render_file_result.

Vision/STT: только санкционированные MockLLM и mock STT-tier (см. testing.mdc).
"""

from __future__ import annotations

import pytest

from core.files.reader import (
    MAX_READ_BUDGET,
    ContentMode,
    FileReadKind,
    PageLayoutKind,
    ReadLane,
    StopReason,
)
from core.files.reader.render import render_file_result
from tests.core.files.corpus.manifest import POSITIVE, CorpusFile
from tests.core.files.corpus.read_helpers import (
    assert_checksum_stable,
    assert_extract_read_lane,
    expected_layout_kind,
    read_args_for,
    read_corpus_raw,
    require_corpus_bytes,
)
from tests.fixtures.file_reader import CorpusReader

_BIG_TEXT = "book-war-and-peace-1225p.txt"
_SMALL_TEXT = "book-war-and-peace-1p.txt"
_CSV = "csv-with-escaped-commas.csv"
_XLSX = "2023-half-year-analyses-by-segment.xlsx"



@pytest.mark.asyncio
@pytest.mark.parametrize("entry", POSITIVE, ids=lambda e: e.relative_path)
@pytest.mark.timeout(180)
async def test_corpus_extract_pipeline_invariants(
    corpus_reader: CorpusReader,
    entry: CorpusFile,
    unique_id: str,
) -> None:
    """Universal Pages + read_lane + checksum для каждого текстового файла корпуса."""
    raw = require_corpus_bytes(entry)
    _, extract = await corpus_reader(entry)
    raw_result = None
    if extract.kind not in (FileReadKind.PDF, FileReadKind.SPREADSHEET, FileReadKind.IMAGE, FileReadKind.ARCHIVE):
        raw_result = await read_corpus_raw(entry, unique_id=unique_id)

    if entry.relative_path == "simple.zip":
        assert extract.page_layout.unit == "entry"
        assert [page.label for page in extract.pages] == ["ideas-page.html", "stanley-cups.csv"]
        assert [page.nested[0].path for page in extract.pages] == [["entry-0"],["entry-1"]]
        assert all(page.nested[0].bytes_b64 is None for page in extract.pages)
    assert extract.kind == entry.expected_kind
    assert_extract_read_lane(entry, extract)
    assert extract.page_layout.kind == expected_layout_kind(extract, raw_result)
    assert extract.page_layout.pages_total == len(extract.pages)
    assert extract.page_layout.pages_total is not None
    assert extract.page_layout.pages_total >= entry.expected_min_pages
    assert_checksum_stable(raw, extract)


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", POSITIVE, ids=lambda e: e.relative_path)
@pytest.mark.timeout(180)
async def test_corpus_first_page_render_completes(
    corpus_reader: CorpusReader,
    entry: CorpusFile,
) -> None:
    """Первая страница: COMPLETE, если влезает в budget; иначе честный BUDGET_EXHAUSTED."""
    _, extract = await corpus_reader(entry)
    args = read_args_for(entry, page_start=0, page_end=0, budget=MAX_READ_BUDGET)
    rendered = await render_file_result(extract, args, tool_name="read_file", budget=MAX_READ_BUDGET)

    assert rendered.success is True
    assert rendered.pages_processed >= 1
    assert extract.page_layout.pages_total is not None
    if extract.page_layout.pages_total <= 1:
        if rendered.stop_reason == StopReason.BUDGET_EXHAUSTED:
            assert rendered.truncated is True
            assert rendered.complete is False
            assert rendered.continuation.has_more is True
            return
        assert rendered.stop_reason == StopReason.COMPLETE
        assert rendered.complete is True
        assert rendered.continuation.has_more is False
        assert rendered.continuation.next_actions == []
    else:
        assert rendered.continuation.has_more is True
        assert rendered.stop_reason in (
            StopReason.PAGE_END_REACHED,
            StopReason.COMPLETE,
            StopReason.BUDGET_EXHAUSTED,
        )


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_big_text_splits_into_virtual_pages(
    corpus_reader: CorpusReader,
) -> None:
    _, extract = await corpus_reader(_BIG_TEXT)
    assert extract.read_lane == ReadLane.TEXT
    assert extract.page_layout.kind == PageLayoutKind.VIRTUAL
    assert extract.page_layout.page_size > 0
    assert extract.page_layout.pages_total is not None
    assert extract.page_layout.pages_total > 1


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_budget_truncates_and_offers_continuation(
    corpus_reader: CorpusReader,
) -> None:
    entry, extract = await corpus_reader(_BIG_TEXT)
    args = read_args_for(entry, budget=2_000)
    result = await render_file_result(extract, args, tool_name="read_file", budget=2_000)

    assert result.stop_reason == StopReason.BUDGET_EXHAUSTED
    assert result.truncated is True
    assert result.complete is False
    total_chars = sum(r.span_chars for r in result.results)
    assert total_chars <= 2_000
    assert result.continuation.has_more is True
    assert result.continuation.next_page_start == 0
    assert result.continuation.next_offset == 2_000
    assert result.results[0].span_chars == 2_000
    assert result.continuation.next_actions


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_drilldown_reads_next_window_from_same_extract(
    corpus_reader: CorpusReader,
) -> None:
    entry, extract = await corpus_reader(_BIG_TEXT)
    first = await render_file_result(
        extract, read_args_for(entry, budget=2_000), tool_name="read_file", budget=2_000
    )
    next_start = first.continuation.next_page_start

    second = await render_file_result(
        extract,
        read_args_for(entry, page_start=next_start, page_end=next_start, budget=MAX_READ_BUDGET),
        tool_name="read_file",
        budget=MAX_READ_BUDGET,
    )
    assert second.pages_processed == 1
    assert second.results[0].page == next_start
    assert second.results[0].content_mode == ContentMode.FULL


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_small_text_completes_within_budget(
    corpus_reader: CorpusReader,
) -> None:
    entry, extract = await corpus_reader(_SMALL_TEXT)
    result = await render_file_result(
        extract, read_args_for(entry), tool_name="read_file", budget=MAX_READ_BUDGET
    )
    assert result.complete is True
    assert result.stop_reason == StopReason.COMPLETE
    assert result.continuation.has_more is False


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_csv_virtual_pages_respect_row_boundaries(
    corpus_reader: CorpusReader,
) -> None:
    _, extract = await corpus_reader(_CSV)
    assert extract.page_layout.kind == PageLayoutKind.VIRTUAL
    for page in extract.pages:
        if page.text and "\n" in page.text:
            assert not page.text.startswith("\n")


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_xlsx_uses_native_page_layout(
    corpus_reader: CorpusReader,
) -> None:
    entry, extract = await corpus_reader(_XLSX)
    assert extract.page_layout.kind == PageLayoutKind.NATIVE
    result = await render_file_result(
        extract, read_args_for(entry), tool_name="read_file", budget=MAX_READ_BUDGET
    )
    assert result.pages_total == extract.page_layout.pages_total


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_page_start_out_of_range_reports_stop_reason(
    corpus_reader: CorpusReader,
) -> None:
    entry, extract = await corpus_reader(_SMALL_TEXT)
    assert extract.page_layout.pages_total is not None
    huge = extract.page_layout.pages_total + 5
    result = await render_file_result(
        extract,
        read_args_for(entry, page_start=huge),
        tool_name="read_file",
        budget=MAX_READ_BUDGET,
    )
    assert result.stop_reason == StopReason.OUT_OF_RANGE
    assert result.pages_processed == 0
