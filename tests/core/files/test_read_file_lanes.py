"""read_file lanes: engine auto-detects lane per file type."""

from __future__ import annotations

import pytest

from core.files.reader import ContentMode, ReadLane
from tests.core.files.corpus.manifest import POSITIVE
from tests.fixtures.file_reader import ReadCorpusFile

_AUTO_DETECT = (
    ("fake-text.txt", ReadLane.TEXT),
    ("pdf/DA-1p.pdf", ReadLane.TEXT),
    ("pdf/single_table.pdf", ReadLane.TEXT),
    ("stanley-cups.xlsx", ReadLane.TEXT),
    ("simple.docx", ReadLane.TEXT),
    ("img/example.jpg", ReadLane.TEXT),
)


@pytest.mark.parametrize(("relative_path", "expected_lane"), _AUTO_DETECT)
@pytest.mark.timeout(300)
async def test_read_file_auto_detects_lane(
    read_corpus_file: ReadCorpusFile, relative_path: str, expected_lane: ReadLane, mock_llm_redis,
) -> None:
    entry = next(e for e in POSITIVE if e.relative_path == relative_path)
    if entry.uses_vision_llm or expected_lane == ReadLane.VISION:
        await mock_llm_redis([{"type": "text", "content": "MOCK_VISION"}] * 8)
    result = await read_corpus_file(entry)
    assert result.read_lane == expected_lane
    assert "MOCK_VISION" not in str(result.results)


@pytest.mark.timeout(120)
async def test_read_file_on_image_explicit_ocr_uses_vision(read_corpus_file: ReadCorpusFile, mock_llm_redis) -> None:
    await mock_llm_redis([{"type": "text", "content": "MOCK_VISION"}] * 8)
    result = await read_corpus_file("img/example.jpg", image_mode="ocr")
    assert result.read_lane == ReadLane.VISION
    assert "MOCK_VISION" in str(result.results)


@pytest.mark.timeout(300)
async def test_read_file_pdf_text_page_range(read_corpus_file: ReadCorpusFile) -> None:
    result = await read_corpus_file("pdf/multi-column-2p.pdf", page_start=0, page_end=1)
    assert len(result.results) >= 1


@pytest.mark.timeout(300)
async def test_read_file_large_pdf_text_extraction(read_corpus_file: ReadCorpusFile) -> None:
    result = await read_corpus_file("pdf/DA-1p.pdf", page_start=0, page_end=0)
    assert result.results[0].page == 0


@pytest.mark.timeout(180)
async def test_read_file_audio_uses_stt_lane(read_corpus_file: ReadCorpusFile) -> None:
    result = await read_corpus_file("CantinaBand3.wav")
    assert result.read_lane == ReadLane.STT
    if result.results:
        assert result.results[0].content_mode in (ContentMode.STT, ContentMode.FULL)
