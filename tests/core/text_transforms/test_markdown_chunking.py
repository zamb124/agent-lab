"""Чанки для платформенного Markdown formatter."""

from __future__ import annotations

import pytest

from core.text_transforms.chunking import split_text_into_markdown_chunks


def test_split_single_chunk_under_limit() -> None:
    t = "hello\n\nworld"
    assert split_text_into_markdown_chunks(t, 1000) == [t]


def test_split_multiple_chunks_respects_paragraph_boundary() -> None:
    parts = ["a" * 100, "b" * 100]
    body = "\n\n".join(parts)
    chunks = split_text_into_markdown_chunks(body, 150)
    assert len(chunks) >= 2
    assert all(c.strip() for c in chunks)


def test_split_invalid_max_raises() -> None:
    with pytest.raises(ValueError):
        split_text_into_markdown_chunks("x", 0)


def test_fits_output_for_single_long_unicode_line() -> None:
    from core.llm_context import TiktokenTokenCounter

    counter = TiktokenTokenCounter()
    source = "Статья🌿#2026" * 130
    chunks = split_text_into_markdown_chunks(source, 4096, fits=lambda part: counter.count_text(part) <= 120)
    assert len(chunks) > 1
    assert "".join(chunks) == source
    assert all(0 < counter.count_text(chunk) <= 120 for chunk in chunks)
    with pytest.raises(ValueError, match="no room"):
        split_text_into_markdown_chunks(source, 4096, fits=lambda _: False)
