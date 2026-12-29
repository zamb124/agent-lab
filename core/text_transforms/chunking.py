"""Preserve source whitespace while respecting Markdown input and expansion limits."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from core.llm_context.compiler import LLMContextBudgetError
from core.llm_context.documents import document_ranges


def split_text_into_markdown_chunks(
    text: str, max_chunk_chars: int, *, fits: Callable[[str], bool] | None = None,
    max_calls: int | None = None,
) -> list[str]:
    if max_chunk_chars <= 0:
        raise ValueError("max_chunk_chars must be positive")
    if not text.strip():
        return []

    def accepted(chunk: str) -> bool:
        return len(chunk) <= max_chunk_chars and (fits is None or fits(chunk))

    return [
        text[start:end] for start, end in document_ranges(
            text, accepted, len(text) if max_calls is None else max_calls,
        )
    ]

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_RULE_CELL = re.compile(r"\s*:?-{3,}:?\s*")
_LINK = re.compile(r"\]\(|https?://|^ {0,3}\[[^\]]+\]:", re.I)


def _table_rule(line: str) -> bool:
    cells = line.strip().strip("|").split("|")
    return "|" in line and all(_RULE_CELL.fullmatch(cell) for cell in cells)


def _literal_ranges(text: str) -> Iterator[tuple[int, int]]:
    """An existing fenced example, table or link must never be split or regenerated."""
    lines = text.splitlines(keepends=True)
    index = offset = 0
    while index < len(lines):
        line = lines[index]
        start = offset
        index += 1
        offset += len(line)
        opening = _FENCE.match(line)
        if opening:
            marker = opening[1]
            while index < len(lines):
                line = lines[index]
                index += 1
                offset += len(line)
                closing = _FENCE.match(line)
                if closing and closing[1].startswith(marker) and not line[closing.end():].strip():
                    break
            else:
                raise ValueError("Unclosed Markdown code fence")
        elif "|" in line and index < len(lines) and _table_rule(lines[index]):
            while index < len(lines) and "|" in lines[index]:
                offset += len(lines[index])
                index += 1
        elif not _LINK.search(line):
            continue
        yield start, offset


@dataclass(frozen=True, slots=True)
class MarkdownSection:
    literal: str
    chunks: tuple[str, ...] = ()


def plan_markdown(
    text: str, max_chunk_chars: int, *, fits: Callable[[str], bool] | None, max_calls: int, whole: bool,
) -> list[MarkdownSection]:
    sections: list[MarkdownSection] = []
    position = count = 0
    for start, end in [*_literal_ranges(text), (len(text), len(text))]:
        prose = text[position:start]
        if prose.strip():
            chunks = split_text_into_markdown_chunks(
                prose.strip(), max_chunk_chars, fits=fits, max_calls=max_calls - count,
            )
            count += len(chunks)
            if whole and count > 1:
                raise LLMContextBudgetError("Whole Markdown input does not fit", code="document_whole")
            sections.append(MarkdownSection(prose[:len(prose) - len(prose.lstrip())], tuple(chunks)))
            prose = prose[len(prose.rstrip()):]
        if prose or end > start:
            sections.append(MarkdownSection(prose + text[start:end]))
        position = end
    return sections


def validate_markdown(text: str) -> None:
    for _ in _literal_ranges(text):
        pass
