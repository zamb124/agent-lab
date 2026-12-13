"""Разбор markdown на последовательность текст / таблица / изображение."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Literal, TypeAlias, TypedDict

from core.files.writer.exceptions import FileWriteError

_MD_IMG = re.compile(
    r"!\[([^\]]*)\]\(\s*<?([^>\s)]+)>?\s*(?:\s+[\"'][^\"']*[\"'])?\s*\)",
)


class MarkdownTextSegment(TypedDict):
    kind: Literal["text"]
    raw: str


class MarkdownTableSegment(TypedDict):
    kind: Literal["table"]
    raw: str


class MarkdownImageSegment(TypedDict):
    kind: Literal["image"]
    url: str


MarkdownSegment: TypeAlias = MarkdownTextSegment | MarkdownTableSegment | MarkdownImageSegment


def split_text_and_tables(text: str) -> list[MarkdownTextSegment | MarkdownTableSegment]:
    """Делит фрагмент markdown на блоки text и table (GFM-строки с |)."""
    lines = text.split("\n")
    out: list[MarkdownTextSegment | MarkdownTableSegment] = []
    i = 0
    n = len(lines)
    while i < n:
        if lines[i].strip().startswith("|"):
            block: list[str] = []
            while i < n and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            out.append({"kind": "table", "raw": "\n".join(block)})
        else:
            block = []
            while i < n and not lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            joined = "\n".join(block)
            if joined.strip():
                out.append({"kind": "text", "raw": joined})
    return out


def flatten_markdown_segments(md: str) -> list[MarkdownSegment]:
    """
    Порядок как в исходном markdown: чередование текста (с таблицами) и картинок ![]().
    """
    segments: list[MarkdownSegment] = []
    pos = 0
    for m in _MD_IMG.finditer(md):
        before = md[pos : m.start()]
        if before.strip():
            segments.extend(split_text_and_tables(before))
        url = m.group(2).strip().strip("<>")
        segments.append({"kind": "image", "url": url})
        pos = m.end()
    tail = md[pos:]
    if tail.strip():
        segments.extend(split_text_and_tables(tail))
    return segments


def word_paragraphs(text: str) -> Iterator[tuple[str, str]]:
    """Keep paragraph breaks and map ATX headings and bullets to editable Word styles."""
    paragraph: list[str] = []
    fence = ""
    for raw in text.splitlines():
        line = raw.strip()
        if fence:
            if line.startswith(fence):
                fence = ""
            else:
                yield raw, "No Spacing"
            continue
        heading = re.fullmatch(r"(#{1,6})[ \t]+(.+)", line)
        bullet = re.fullmatch(r"[-*+][ \t]+(.+)", line)
        marker = re.match(r"^```+|^~~~+", line)
        if line and not (heading or bullet or marker):
            paragraph.append(raw)
            continue
        if paragraph:
            yield "\n".join(paragraph).strip(), "Normal"
            paragraph.clear()
        if marker:
            fence = marker.group()
        elif heading:
            yield heading[2], f"Heading {len(heading[1])}"
        elif bullet:
            yield bullet[1], "List Bullet"
    if paragraph:
        yield "\n".join(paragraph).strip(), "Normal"


def parse_gfm_table(raw: str) -> list[list[str]]:
    """Парсит GFM-таблицу в матрицу ячеек; строку-разделитель |---| пропускает."""
    rows: list[list[str]] = []
    for line in raw.strip().split("\n"):
        line_st = line.strip()
        if not line_st.startswith("|"):
            continue
        inner = line_st.strip("|")
        cells = [c.strip() for c in inner.split("|")]
        if not cells:
            continue
        if all(_is_separator_cell(c) for c in cells):
            continue
        rows.append(cells)
    if not rows:
        raise FileWriteError("Failed to parse markdown table (no data rows)")
    return rows


def _is_separator_cell(cell: str) -> bool:
    s = cell.strip()
    if not s:
        return False
    return bool(re.fullmatch(r":?-{3,}:?", s))
