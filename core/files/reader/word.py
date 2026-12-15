"""WordprocessingML body in reading order, with stable virtual pages and picture occurrences."""

from __future__ import annotations

import posixpath
import re
from urllib.parse import unquote
from xml.etree.ElementTree import Element

from core.files.reader.archive import ArchiveBudget, office_package, office_xml
from core.files.reader.exceptions import FileReadError
from core.files.reader.models import (
    DEFAULT_VIRTUAL_PAGE_SIZE,
    ExtractBlock,
    ExtractBlockKind,
    FileReadKind,
    FileReadResult,
    PageLayoutKind,
    ReadAsset,
    ReadAssetKind,
    ReadOptions,
    ReadPage,
)
from core.files.types import ext_to_mime


def _tag(item: Element) -> str:
    return item.tag.rsplit("}", 1)[-1]


def _attribute(item: Element, name: str) -> str:
    return next((v for key, v in item.attrib.items() if key.rsplit("}", 1)[-1] == name), "")


def _table(table: Element) -> str:
    rows: list[list[str]] = []
    for row in table.findall("{*}tr"):
        cells: list[str] = []
        for cell in row.findall("{*}tc"):
            text = "<br>".join(
                "".join(t.text or "" for t in p.iterfind(".//{*}t")) for p in cell.findall("{*}p")
            )
            cells.append(text.replace("\\", "\\\\").replace("|", "\\|"))
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(map(len, rows))
    rows.insert(1, ["---"] * width)
    return "\n".join("| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows)


def _paragraph_kind(item: Element) -> tuple[ExtractBlockKind, int | None]:
    style = item.find("{*}pPr/{*}pStyle")
    name = _attribute(style, "val").lower() if style is not None else ""
    if name.startswith(("title", "heading")):
        level = re.search(r"\d+", name)
        return ExtractBlockKind.HEADING, max(1, int(level.group())) if level else 1
    if name.startswith("list") or item.find("{*}pPr/{*}numPr") is not None:
        return ExtractBlockKind.LIST, None
    return ExtractBlockKind.PARAGRAPH, None


def _body(parts: dict[str, bytes]) -> Element:
    if "word/document.xml" not in parts:
        raise FileReadError("Missing Word main document")
    body = office_xml(parts["word/document.xml"]).find("{*}body")
    if body is None:
        raise FileReadError("Missing Word body")
    return body


def _has_review(parts: dict[str, bytes], body: Element) -> bool:
    return "word/comments.xml" in parts or any(
        _tag(node) in {"ins", "del", "moveTo", "moveFrom", "commentRangeStart", "commentReference"}
        for node in body.iter()
    )


def require_editable_word(raw: bytes) -> None:
    parts = office_package(raw, ArchiveBudget())
    if _has_review(parts, _body(parts)):
        raise FileReadError(
            "Review comments and tracked changes in the editor before modifying this file"
        )


def read_word(raw: bytes, file_name: str, mime: str | None, opts: ReadOptions) -> FileReadResult:
    limits = ArchiveBudget()
    parts = office_package(raw, limits)
    body = _body(parts)
    rels = parts.get("word/_rels/document.xml.rels")
    images: dict[str, str] = {}
    if rels:
        for rel in office_xml(rels):
            if rel.get("TargetMode") == "External" or not rel.get("Type", "").endswith("/image"):
                continue
            target = posixpath.normpath(
                posixpath.join("/word", unquote(rel.get("Target", "")))
            ).lstrip("/")
            images[rel.get("Id", "")] = target

    warnings: list[str] = []
    if _has_review(parts, body):
        warnings.append(
            "Есть исправления или комментарии. Отображается основной текст без истории правок."
        )
    pages: list[ReadPage] = []
    weight = 0

    def append(block: ExtractBlock, asset: ReadAsset | None = None) -> None:
        nonlocal weight
        size = len(block.text) + 2
        if not pages or weight + size > DEFAULT_VIRTUAL_PAGE_SIZE:
            pages.append(ReadPage(index=len(pages), label=f"virtual_{len(pages) + 1}"))
            weight = 0
        page = pages[-1]
        if asset is not None:
            block.asset_index = len(page.assets)
            page.assets.append(asset)
        page.blocks.append(block)
        weight += size

    def picture(node: Element) -> None:
        key = _attribute(node, "embed") or _attribute(node, "id")
        name = images.get(key, "")
        data = parts.get(name)
        media_type = ext_to_mime(posixpath.splitext(name)[1].lower()) if name else None
        if not data or not media_type or not media_type.startswith("image/"):
            warnings.append("Внешний или недоступный рисунок Word пропущен.")
            return
        limits.reserve(entries=1, size=len(data))
        asset = ReadAsset.from_bytes(
            data,
            content_type=media_type,
            kind=ReadAssetKind.EMBEDDED_IMAGE,
            include_bytes=opts.include_asset_bytes,
        )
        append(ExtractBlock(kind=ExtractBlockKind.FIGURE), asset)

    for item in body:
        tag = _tag(item)
        if tag == "tbl":
            append(ExtractBlock(kind=ExtractBlockKind.TABLE, text=_table(item)))
            for node in item.iter():
                if _tag(node) in {"blip", "imagedata"}:
                    picture(node)
            continue
        if tag not in {"p", "sdt", "customXml"}:
            if tag != "sectPr":
                warnings.append("Не удалось отобразить часть документа Word.")
            continue
        kind, level = _paragraph_kind(item)
        text: list[str] = []
        for node in item.iter():
            local = _tag(node)
            if local == "t":
                text.append(node.text or "")
            elif local in {"br", "cr", "tab"}:
                text.append("\t" if local == "tab" else "\n")
            elif local in {"blip", "imagedata"}:
                if text:
                    append(ExtractBlock(kind=kind, text="".join(text), level=level))
                    text.clear()
                picture(node)
        if text:
            append(ExtractBlock(kind=kind, text="".join(text), level=level))
    if not pages:
        pages.append(ReadPage(index=0, label="virtual_1"))
    for page in pages:
        page.text = "\n\n".join(block.text for block in page.blocks if block.text)
    return FileReadResult(
        file_name=file_name,
        content_type=mime,
        detected_kind=FileReadKind.OFFICE,
        page_count=len(pages),
        pages=pages,
        layout_kind=PageLayoutKind.VIRTUAL,
        warnings=list(dict.fromkeys(warnings)),
    )
