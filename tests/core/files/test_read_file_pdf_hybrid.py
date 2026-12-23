"""read_file: vision только если текст единицы непригоден; иначе TEXT + figure."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from core.files.reader import ReadLane
from core.files.reader.models import FileReadKind
from tests.core.files.corpus.models import CorpusFile
from tests.fixtures.file_reader import ReadCorpusFile

_MOCK_VISION = "MOCK_VISION"
_TEXT_MARKER = "Hello PDF text marker"
_TEXT_AND_IMAGE_PDF = CorpusFile(
    "pdf_text_and_image.pdf", FileReadKind.PDF, directory=Path(__file__).parent / "fixtures",
)


@pytest.mark.timeout(300)
async def test_read_file_pdf_scanned_table_uses_hybrid_ocr(
    read_corpus_file: ReadCorpusFile, mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    await mock_llm_redis([{"type": "text", "content": _MOCK_VISION}] * 4)
    result = await read_corpus_file("pdf/single_table.pdf", image_mode="ocr")
    assert result.read_lane == ReadLane.HYBRID
    assert _MOCK_VISION in result.results[0].result


@pytest.mark.timeout(300)
async def test_read_file_pdf_text_only_stays_text_lane(
    read_corpus_file: ReadCorpusFile, mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    await mock_llm_redis([])
    result = await read_corpus_file("pdf/DA-1p.pdf", image_mode="ocr")
    assert result.read_lane == ReadLane.TEXT
    merged = "\n".join(page.result for page in result.results)
    assert merged.strip() and _MOCK_VISION not in merged


@pytest.mark.timeout(300)
async def test_read_file_pdf_text_and_embedded_image_merged(
    read_corpus_file: ReadCorpusFile, mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    await mock_llm_redis([{"type": "text", "content": _MOCK_VISION}] * 8)
    result = await read_corpus_file(_TEXT_AND_IMAGE_PDF, image_mode="ocr")
    assert result.read_lane == ReadLane.HYBRID
    merged = result.results[0].result
    assert _TEXT_MARKER in merged
    assert _MOCK_VISION in merged
    assert "[image 1]" in merged
