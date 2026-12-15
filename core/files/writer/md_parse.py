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


class MarkdownTableSegment(TypedDict):
    kind: Literal["table"]
    rows: list[list[str]]


class MarkdownImageSegment(TypedDict):
    kind: Literal["image"]
    url: str


MarkdownSegment: TypeAlias = MarkdownTextSegment | MarkdownTableSegment | MarkdownImageSegment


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
                table["rows"][-1].append(token.content)
                for image in image_tokens([token]):
                    segments.append({"kind": "image", "url": image_source(image)})
        elif (
            token.type == "inline"
            and token.map
            and token.children
            and any(t.type == "image" for t in token.children)
        ):
            begin, end = token.map
            text("".join(lines[cursor:begin]))
            cursor = end
            fragment = ""
            for child in token.children:
                if child.type == "image":
                    text(fragment)
                    segments.append({"kind": "image", "url": image_source(child)})
                    fragment = ""
                elif child.type in ("hardbreak", "softbreak"):
                    fragment += "\n"
                else:
                    fragment += child.content
            text(fragment)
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
