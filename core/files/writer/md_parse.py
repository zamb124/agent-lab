"""Разбор markdown на последовательность текст / таблица / изображение."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Literal, TypeAlias, TypedDict

from markdown_it.token import Token

from core.files.markdown import markdown_parser
from core.files.writer.exceptions import FileWriteError


class MarkdownTextSegment(TypedDict):
    kind: Literal["text"]
    raw: str


class MarkdownImageSegment(TypedDict):
    kind: Literal["image"]
    url: str
    alt: str
    width_px: int | None


MarkdownInline: TypeAlias = MarkdownTextSegment | MarkdownImageSegment


class MarkdownTableSegment(TypedDict):
    kind: Literal["table"]
    rows: list[list[list[MarkdownInline]]]


MarkdownSegment: TypeAlias = MarkdownInline | MarkdownTableSegment


def image_tokens(tokens: list[Token]) -> Iterator[Token]:
    for token in tokens:
        if token.type == "image":
            yield token
        elif token.children:
            yield from image_tokens(token.children)


def image_source(token: Token) -> str:
    src = token.attrGet("src")
    if not isinstance(src, str) or not src:
        raise FileWriteError("Image has no source")
    return src


def image_width_px(token: Token) -> int | None:
    width = token.attrGet("width")
    if width is None:
        return None
    match = re.fullmatch(r"([1-9][0-9]{0,3})(?:px)?", str(width))
    if match is None:
        raise FileWriteError("Image width must be a positive number of pixels (1–9999)")
    return int(match[1])


def _inline_segments(token: Token) -> Iterator[MarkdownInline]:
    children = token.children or []
    if not any(item.type == "image" for item in children):
        yield {"kind": "text", "raw": token.content}
        return
    fragment = ""
    for child in children:
        if child.type == "image":
            if fragment.strip():
                yield {"kind": "text", "raw": fragment.strip("\r\n")}
            yield {
                "kind": "image", "url": image_source(child), "alt": child.content,
                "width_px": image_width_px(child),
            }
            fragment = ""
        elif child.type in ("hardbreak", "softbreak"):
            fragment += "\n"
        else:
            fragment += child.content
    if fragment.strip():
        yield {"kind": "text", "raw": fragment.strip("\r\n")}


def flatten_markdown_segments(md: str) -> list[MarkdownSegment]:
    """Preserve original editable paragraphs and use CommonMark boundaries for media and tables."""
    tokens = markdown_parser().parse(md)
    lines = md.splitlines(keepends=True)
    segments: list[MarkdownSegment] = []
    cursor = 0
    table: MarkdownTableSegment | None = None

    def text(raw: str) -> None:
        if raw.strip():
            segments.append({"kind": "text", "raw": raw.strip("\r\n")})

    for token in tokens:
        if token.type == "table_open" and token.map:
            begin, end = token.map
            text("".join(lines[cursor:begin]))
            cursor = end
            table = {"kind": "table", "rows": []}
            segments.append(table)
        elif token.type == "table_close":
            table = None
        elif table is not None:
            if token.type == "tr_open":
                table["rows"].append([])
            elif token.type == "inline":
                table["rows"][-1].append(list(_inline_segments(token)))
        elif (
            token.type == "inline"
            and token.map
            and token.children
            and any(t.type == "image" for t in token.children)
        ):
            begin, end = token.map
            text("".join(lines[cursor:begin]))
            cursor = end
            segments.extend(_inline_segments(token))
    text("".join(lines[cursor:]))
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
