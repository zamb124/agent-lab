"""Тесты FileWriter: классификация, markdown, таблицы, вставка картинок по URL.

Артефакты: см. tests/core/files/file_writer_output/ (каталог очищается в начале сессии).
"""

from __future__ import annotations

import base64
import zipfile
from io import BytesIO
from unittest.mock import patch

import pytest

from core.files.writer import FileWriteError, FileWriter, classify_content
from core.files.writer.models import ContentKind
from tests.core.files.file_writer_artifacts import overwrite_artifact

MIN_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_classify_markdown_header() -> None:
    assert classify_content("# Title\n\nbody") == ContentKind.MARKDOWN


def test_classify_image_only_markdown() -> None:
    assert classify_content("![](https://example.com/a.png)") == ContentKind.MARKDOWN


def test_build_markdown_md_file() -> None:
    w = FileWriter()
    r = w.build_bytes("# x", "note.md", content_mode="markdown")
    _ = overwrite_artifact("unit_note.md", r.data)
    assert r.conversion_applied is True
    assert b"# x" in r.data


def test_build_raw_bytes() -> None:
    w = FileWriter()
    r = w.build_bytes(b"\xff\xfe", "f.bin", content_mode="raw")
    _ = overwrite_artifact("unit_raw.bin", r.data)
    assert r.conversion_applied is False
    assert r.data == b"\xff\xfe"


def test_unsupported_markdown_target() -> None:
    w = FileWriter()
    with pytest.raises(FileWriteError, match="is not supported"):
        _ = w.build_bytes("# x", "z.png", content_mode="markdown")


def _fetch_png(url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
    assert url.startswith("https://")
    assert max_bytes >= len(MIN_PNG)
    assert timeout_seconds > 0
    return MIN_PNG, "image/png"


def test_docx_with_patched_image_fetch() -> None:
    w = FileWriter()

    md = "Hello\n\n![](https://example.com/x.png)\n\nBye"
    with patch("core.files.writer.service.fetch_url_bytes", side_effect=_fetch_png):
        r = w.build_bytes(md, "out.docx", content_mode="markdown")
    _ = overwrite_artifact("unit_patched_image.docx", r.data)
    assert r.content_type.startswith("application/vnd.openxmlformats")
    zf = zipfile.ZipFile(BytesIO(r.data))
    names = zf.namelist()
    assert "word/document.xml" in names
    xml = zf.read("word/document.xml").decode("utf-8")
    assert "Hello" in xml and "Bye" in xml


def test_xlsx_table_and_image() -> None:
    w = FileWriter()

    md = "Intro line\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n![](https://cdn.example.com/i.png)"
    with patch("core.files.writer.service.fetch_url_bytes", side_effect=_fetch_png):
        r = w.build_bytes(md, "sheet.xlsx", content_mode="markdown")
    _ = overwrite_artifact("unit_table_image.xlsx", r.data)
    assert "spreadsheetml" in r.content_type
    zf = zipfile.ZipFile(BytesIO(r.data))
    assert any(n.startswith("xl/media/") for n in zf.namelist())


def test_html_embeds_http_images() -> None:
    w = FileWriter()

    md = "![](https://img.example/z.png)"
    with patch("core.files.writer.service.fetch_url_bytes", side_effect=_fetch_png):
        r = w.build_bytes(md, "p.html", content_mode="markdown")
    _ = overwrite_artifact("unit_http_images.html", r.data)
    html = r.data.decode("utf-8")
    assert "data:image/png;base64," in html


def test_pdf_builds() -> None:
    w = FileWriter()
    r = w.build_bytes("# H\n\npara", "a.pdf", content_mode="markdown")
    _ = overwrite_artifact("unit_simple.pdf", r.data)
    assert r.data[:5] == b"%PDF-"


def test_platform_image_roundtrip_and_fenced_examples() -> None:
    uri = "platform-file:asset"
    writer = FileWriter(media={uri: (MIN_PNG, "image/png")})
    md = (
        "A | B\n---|---\n"
        + r"a\|b | c"
        + "\n\n![Подпись]("
        + uri
        + ")\n\n~~~\n![demo](https://example.org/a)\n~~~"
    )
    for ext in ["html", "docx", "xlsx", "pdf"]:
        result = writer.build_bytes(md, "out." + ext, content_mode="markdown")
        assert result.data
        if ext == "html":
            assert b"data:image/png;base64" in result.data
            assert b'src="https:' not in result.data
        if ext in ("docx", "xlsx"):
            with zipfile.ZipFile(BytesIO(result.data)) as archive:
                assert len([name for name in archive.namelist() if "/media/" in name]) == 1
                if ext == "docx":
                    assert b"a|b" in archive.read("word/document.xml")
    with pytest.raises(FileWriteError):
        _ = FileWriter(media={}).build_bytes(
            "![x](https://example.org/a)", "out.html", content_mode="markdown"
        )


@pytest.mark.parametrize("outer_pipes", [True, False])
def test_table_export_roundtrip(outer_pipes: bool) -> None:
    from html.parser import HTMLParser

    import pymupdf
    from docx import Document
    from openpyxl import load_workbook

    rows = [["Article", "Amount"], ["Alpha", "137"], ["Beta", "204"]]
    expected = [value for row in rows for value in row]
    table = [" | ".join(row) for row in rows]
    table.insert(1, "---|---")
    if outer_pipes:
        table = ["| " + line + " |" for line in table]
    markdown = "\n".join(table)

    def export(ext: str) -> bytes:
        return FileWriter().build_bytes(markdown, "table." + ext, content_mode="markdown").data

    class Cells(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.cells: list[str] = []
            self.in_cell = False

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            self.in_cell = tag in {"th", "td"}

        def handle_endtag(self, tag: str) -> None:
            self.in_cell = False

        def handle_data(self, data: str) -> None:
            if self.in_cell:
                self.cells.append(data.strip())

    parser = Cells()
    parser.feed(export("html").decode())
    assert parser.cells == expected
    doc = Document(BytesIO(export("docx")))
    assert [[cell.text for cell in row.cells] for row in doc.tables[0].rows] == rows
    workbook = load_workbook(BytesIO(export("xlsx")), read_only=True)
    try:
        sheet = workbook.worksheets[0]
        assert [[str(value) for value in row] for row in sheet.values if any(row)] == rows
    finally:
        workbook.close()
    with pymupdf.open(stream=export("pdf"), filetype="pdf") as pdf:
        assert pdf[0].get_text().split() == expected
    assert export("txt").decode() == markdown


def test_word_internal_picture_preserves_order_and_relationship() -> None:
    from docx import Document

    uri = "platform-file:asset"
    writer = FileWriter(media={uri: (MIN_PNG, "image/png")})
    result = writer.build_bytes(
        f"Before\n\n![Alt]({uri})\n\nAfter", "report.docx", content_mode="markdown"
    )
    doc = Document(BytesIO(result.data))
    assert len(doc.inline_shapes) == 1
    assert [p.text for p in doc.paragraphs if p.text] == ["Before", "After"]
    with zipfile.ZipFile(BytesIO(result.data)) as archive:
        xml = archive.read("word/document.xml")
        assert xml.index(b"Before") < xml.index(b"w:drawing") < xml.index(b"After")
        assert b"platform-file:" not in xml
        assert b"media/image1.png" in archive.read("word/_rels/document.xml.rels")
        assert archive.read("word/media/image1.png") == MIN_PNG


def test_auto_never_decodes_ordinary_text_as_binary() -> None:
    writer = FileWriter()
    for text in ["hello " * 1200, "A" * 256, base64.b64encode(MIN_PNG).decode()]:
        assert writer.build_bytes(text, "report.txt").data == text.encode()
    assert (
        writer.build_bytes(
            base64.b64encode(MIN_PNG).decode(), "photo.png", content_mode="base64"
        ).data
        == MIN_PNG
    )
