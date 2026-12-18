"""Единое Markdown-представление страниц и ссылок на вложения."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from urllib.parse import parse_qs, quote, unquote

from core.files.reader.models import (
    NESTED_OMITTED_STUB,
    ContentMode,
    ExtractBlock,
    ExtractBlockKind,
    FileExtract,
    FileReadKind,
    NestedContent,
    PageLayoutKind,
    UniversalPage,
)
from core.files.selection import FileSelection


def markdown_table(rows: Iterable[Iterable[str | None]]) -> str:
    """Render a rectangular table without letting cell values split columns or rows."""
    cells = [
        [
            (value or "").replace("\\", "\\\\").replace("|", "\\|")
            .replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
            for value in row
        ]
        for row in rows
    ]
    width = max(map(len, cells), default=0)
    if not width:
        return ""
    cells.insert(1, ["---"] * width)
    return "\n".join("| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in cells)


def nested_anchor(*, page_index: int, nest_index: int) -> str:
    if page_index < 0 or nest_index < 1:
        raise ValueError("page_index must be >= 0 and nest_index must be >= 1")
    return f"p{page_index}_n{nest_index}"


def nested_original_name(*, parent_name: str, anchor: str) -> str:
    parent = parent_name.strip()
    if not parent:
        raise ValueError("parent_name is required")
    return f"{parent}#{anchor}"


def file_uri(selection: FileSelection) -> str:
    uri = "platform-file:" + quote(selection.file_id, safe="")
    if selection.checksum:
        uri += "?checksum=" + quote(selection.checksum, safe="")
    if selection.path:
        if not selection.checksum:
            raise ValueError("Missing root checksum")
        uri += "&path=" + "/".join(quote(anchor, safe="") for anchor in selection.path)
    return uri


def selection_from_uri(uri: str) -> FileSelection:
    if not uri.startswith("platform-file:"):
        raise ValueError("Attach the image first and use ![caption](platform-file:ID)")
    file_id, _, query = uri.removeprefix("platform-file:").partition("?")
    params = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=2)
    if any(
        key not in {"checksum", "path"} or len(values) != 1 or not values[0]
        for key, values in params.items()
    ):
        raise ValueError("Invalid platform file URL")
    if "path" in params and "checksum" not in params:
        raise ValueError("Missing root checksum")
    return FileSelection(
        file_id=unquote(file_id),
        checksum=params["checksum"][0] if "checksum" in params else None,
        path=params["path"][0].split("/") if "path" in params else [],
    )


def bind_nested_locations(items: list[NestedContent], ref: FileSelection) -> None:
    for item in items:
        item.path = [*ref.path, item.anchor]
        if ref.checksum and len(item.path) <= 8:
            item.ref = FileSelection(file_id=ref.file_id, checksum=ref.checksum, path=item.path)


def nested_markdown_ref(item: NestedContent, *, omitted: bool = False) -> str:
    if omitted:
        return f"![{item.anchor}]({NESTED_OMITTED_STUB})"
    if item.ref:
        marker = "!" if item.content_type.startswith("image/") else ""
        return f"{marker}[{item.anchor}]({file_uri(item.ref)})"
    if item.file_id:
        marker = "!" if item.content_type.startswith("image/") else ""
        return f"{marker}[{item.anchor}](platform-file:{item.file_id})"
    if item.content_type.startswith("image/"):
        return f"![{item.anchor}]"
    return f"[{item.anchor}](nested:{item.original_name})"


def _block_to_markdown(block: ExtractBlock) -> str:
    text = block.text.strip()
    if not text:
        return ""
    if block.kind is ExtractBlockKind.HEADING:
        level = block.level if block.level is not None else 1
        hashes = "#" * min(max(level, 1), 6)
        return f"{hashes} {text}"
    if block.kind is ExtractBlockKind.CODE:
        return f"```\n{text}\n```"
    if block.kind is ExtractBlockKind.FIGURE:
        return ""
    return text


def page_to_markdown(
    page: UniversalPage,
    *,
    nested: list[NestedContent],
    recursive_texts: dict[str, str] | None = None,
    omitted_anchors: set[str] | None = None,
) -> str:
    """Markdown страницы: блоки + якоря nested (+ optional recursive OCR под якорем)."""
    parts: list[str] = []
    items = [item for item in nested if item.page_index == page.index]
    shown: set[int] = set()

    def insert(index: int) -> None:
        if index in shown or index >= len(items):
            return
        shown.add(index)
        item = items[index]
        parts.append(nested_markdown_ref(item, omitted=item.anchor in (omitted_anchors or ())))
        description = (recursive_texts or {}).get(item.anchor, "").strip()
        if description:
            parts.append(f"[nested {item.anchor}]\n{description}")

    for block in page.blocks:
        if block.asset_index is not None:
            insert(block.asset_index)
        elif rendered := _block_to_markdown(block):
            parts.append(rendered)
    if not parts and page.text.strip():
        parts.append(page.text.strip())
    for index in range(len(items)):
        insert(index)
    return "\n\n".join(parts)


def strip_nested_bytes(items: list[NestedContent]) -> list[NestedContent]:
    return [item.model_copy(update={"bytes_b64": None}) for item in items]


def page_separator(extract: FileExtract) -> str:
    if extract.page_layout.kind == PageLayoutKind.VIRTUAL:
        return "" if extract.kind == FileReadKind.TEXT else "\n\n"
    return "\n\n---\n\n"


def image_reference(source: FileSelection | None) -> str:
    return f"![image]({file_uri(source)})" if source else "[image]"


def render_markdown_page(
    extract: FileExtract,
    page: UniversalPage,
    *,
    source: FileSelection | None = None,
    nested: list[NestedContent] | None = None,
    recursive_texts: dict[str, str] | None = None,
    omitted_anchors: set[str] | None = None,
) -> str:
    if source and source.ocr_id:
        return page.text
    if extract.kind == FileReadKind.IMAGE and not page.nested:
        if source is None and extract.file_id:
            source = FileSelection(file_id=extract.file_id, checksum=extract.source_checksum)
        link = image_reference(source)
        if page.content_mode == ContentMode.VISION and page.text.strip():
            return link + "\n\n" + page.text
        return link
    if not page_separator(extract):
        return page.text
    return page_to_markdown(
        page,
        nested=page.nested if nested is None else nested,
        recursive_texts=recursive_texts,
        omitted_anchors=omitted_anchors,
    )


def markdown_pages(
    extract: FileExtract, *, start: int = 0, end: int = -1,
) -> Iterator[tuple[int, str]]:
    """Physical page indexes are preserved even when a page has no text."""
    for page in extract.pages:
        if page.index >= start and (end < 0 or page.index <= end):
            yield page.index, render_markdown_page(extract, page)


def extract_markdown(extract: FileExtract, *, start: int = 0, end: int = -1) -> str:
    """The same Markdown and page boundaries as search, comparison and assembly."""
    return page_separator(extract).join(text for _, text in markdown_pages(extract, start=start, end=end))


__all__ = [
    "extract_markdown",
    "markdown_pages",
    "bind_nested_locations",
    "selection_from_uri",
    "file_uri",
    "page_separator",
    "render_markdown_page",
    "nested_anchor",
    "nested_markdown_ref",
    "nested_original_name",
    "page_to_markdown",
    "strip_nested_bytes",
]
