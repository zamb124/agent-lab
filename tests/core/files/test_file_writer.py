"""Тесты FileWriter: классификация, markdown, таблицы, вставка картинок по URL.

Артефакты: file_writer_output/<worker>/ внутри отчёта запуска.
"""

from __future__ import annotations

import base64
import zipfile
from io import BytesIO
from unittest.mock import patch

import pytest

from core.files.writer import FileWriteError, FileWriter, classify_content
from core.files.writer.models import ContentKind, WriteOptions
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


@pytest.mark.asyncio
@pytest.mark.parametrize(("extension", "charset"), [("html", "utf-8"), ("txt", "cp1251")])
async def test_retry_preserves_writer_bytes_and_mime(frontend_di, unique_id: str, extension: str, charset: str) -> None:
    from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
    from core.files.retention import FileRetentionKind, FileRetentionSpec

    spec = FileCreateSpec(
        source_kind=FileSourceKind.PLATFORM_AUXILIARY, source_ref=FileSourceRef(delivery_id=unique_id),
        retention=FileRetentionSpec(kind=FileRetentionKind.PLATFORM_DEFAULT),
    )
    files = frontend_di.files_service
    writer = FileWriter(files_service=files, default_spec=spec)
    options = WriteOptions(text_encoding="windows-1251")
    name = f"{unique_id}.{extension}"
    source = "# Расписание"
    built = writer.build_bytes(source, name, options=options)
    assert "Расписание" in built.data.decode(charset)
    assert built.content_type.endswith("charset=" + charset)
    first = await writer.write(content=source, original_name=name, options=options)
    try:
        replay = await writer.write(content=source, original_name=name, options=options)
        assert replay.file_id == first.file_id
        assert replay.checksum == first.checksum == built.checksum_sha256_hex
        assert replay.content_type == first.content_type == built.content_type
    finally:
        _ = await files.delete(first.file_id)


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
        text = pdf[0].get_text()
        assert isinstance(text, str) and text.split() == expected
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


def test_table_picture_stays_in_cell_with_caption_and_text_fallback() -> None:
    import pymupdf
    from docx import Document

    from tests.core.files.golden.bytes import png_with_text

    uri = "platform-file:private-image"
    png = png_with_text("EXHIBIT", width=960, height=320)
    markdown = (
        "| Item | Evidence |\n|---|---|\n"
        f"| Invoice | ![Stamp]({uri}) Figure 1 |\n"
        "| Delivery | Approved |"
    )
    writer = FileWriter(media={uri: (png, "image/png")})

    def render(ext: str) -> bytes:
        return writer.build_bytes(markdown, f"proof.{ext}", content_mode="markdown").data

    word = Document(BytesIO(render("docx")))
    table, = word.tables
    cell = table.cell(1, 1)
    assert cell.text.strip() == "Figure 1" and table.cell(1, 0).text == "Invoice"
    assert not word.paragraphs and "private-image" not in table._tbl.xml
    assert len(cell._tc.xpath(".//w:drawing")) == 1
    picture, = word.inline_shapes
    assert 0 < picture.width < cell.width
    assert picture.width / picture.height == pytest.approx(3, rel=0.001)
    with pymupdf.open(stream=render("pdf"), filetype="pdf") as pdf:
        page = pdf[0]
        image, = page.get_image_info()
        bounds = pymupdf.Rect(image["bbox"])
        caption, = page.search_for("Figure 1")
        header, = page.search_for("Evidence")
        following, = page.search_for("Approved")
        assert header.y1 <= bounds.y0 < bounds.y1 <= caption.y0 < following.y0
        assert 0 <= bounds.x0 - header.x0 < 1 and bounds.x1 < page.rect.x1
        assert bounds.width / bounds.height == pytest.approx(3, rel=0.001)
        assert "private-image" not in page.get_text()
    from xml.etree import ElementTree

    with zipfile.ZipFile(BytesIO(render("xlsx"))) as workbook:
        drawing = ElementTree.fromstring(workbook.read("xl/drawings/drawing1.xml"))
        assert drawing.findtext(".//{*}from/{*}col") == "1"
        assert drawing.findtext(".//{*}from/{*}row") == "1"
        sheet = workbook.read("xl/worksheets/sheet1.xml")
        assert b"Figure 1" in sheet and b"private-image" not in sheet and b' r="B3"' in sheet
    text = render("txt").decode()
    assert "Invoice\t[Image: Stamp] Figure 1" in text and "private-image" not in text
    assert render("md").decode() == markdown


def test_resize_and_replace_only_second_picture() -> None:
    import pymupdf
    from docx import Document

    from core.files.checksum import compute_content_checksum_sha256
    from core.files.operations import EditFileArgs
    from tests.core.files.golden.bytes import png_with_text

    first = "platform-file:stamp"
    second = "platform-file:updated"
    writer = FileWriter(media={
        first: (png_with_text("Original"), "image/png"),
        second: (png_with_text("New"), "image/png"),
    })
    link = f"![Stamp]({first})"
    markdown = link + "{width=96px}\n\n" + link + "{width=192px}"
    edit = EditFileArgs(
        file_id="stamps", search_text=link, replacement_text=f"![Approved]({second})",
        expected_checksum=compute_content_checksum_sha256(markdown.encode()),
    )
    with pytest.raises(ValueError, match="matched 2"):
        edit.apply(markdown)
    revised, count = edit.model_copy(update={"occurrence": 2}).apply(markdown)
    assert count == 1 and revised.startswith(link + "{width=96px}")
    assert revised.endswith(f"![Approved]({second})" + "{width=192px}")
    assert edit.model_copy(update={"replace_all": True}).apply(markdown)[1] == 2
    for text, unique_images in [(markdown, 1), (revised, 2)]:
        data = writer.build_bytes(text, "report.docx", content_mode="markdown").data
        with zipfile.ZipFile(BytesIO(data)) as archive:
            assert len([name for name in archive.namelist() if "/media/" in name]) == unique_images
            if text == revised:
                assert b'descr="Approved"' in archive.read("word/document.xml")
        doc = Document(BytesIO(data))
        assert [image.width.inches for image in doc.inline_shapes] == [1, 2]
        data = writer.build_bytes(text, "report.pdf", content_mode="markdown").data
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            widths = [pymupdf.Rect(item["bbox"]).width for item in pdf[0].get_image_info()]
            assert widths == pytest.approx([72, 144])
        html = writer.build_bytes(text, "report.html", content_mode="markdown").data
        assert b'width="96"' in html and b'width="192"' in html and b"platform-file:" not in html
    with pytest.raises(FileWriteError, match="width"):
        writer.build_bytes(link + "{width=0}", "invalid.docx", content_mode="markdown")


def test_text_export_keeps_public_images_without_private_destinations() -> None:
    public = "https://example.org/figure.png"
    md = (
        f"![Figure]({public})\n\n"
        "![Stamp](platform-file:internal-stamp)\n\n"
        "![Invoice](https://storage.example.org/image?X-Amz-Signature=private-key)"
    )
    text = FileWriter().build_bytes(md, "images.txt", content_mode="markdown").data.decode()
    assert public in text and "Figure" in text
    assert "[Image: Stamp]" in text and "[Image: Invoice]" in text
    assert "internal-stamp" not in text and "private-key" not in text


def test_portable_image_and_footnote_exports_drop_private_destinations() -> None:
    from bs4 import BeautifulSoup

    uri = "platform-file:contract-diagram"
    writer = FileWriter(media={uri: (MIN_PNG, "image/png")})
    md = (
        "Payment[^terms] and delivery[^terms].\n\n"
        f"![Stamp]({uri})\n\n"
        "[^terms]: See [Appendix](platform-file:private-appendix) and "
        "[invoice](https://storage.example.test/object?X-Amz-Signature=private-key)."
    )
    html = writer.build_bytes(md, "report.html", content_mode="markdown").data.decode()
    text = writer.build_bytes(md, "report.txt", content_mode="markdown").data.decode()
    for output in (html, text):
        assert "platform-file:" not in output and "private-key" not in output
        assert "Appendix" in output and "invoice" in output
    parsed = BeautifulSoup(html, "html.parser")
    image, = parsed.select("img")
    assert image["alt"] == "Stamp"
    assert base64.b64decode(str(image["src"]).split(",", 1)[1]) == MIN_PNG
    assert len(parsed.select(".footnote-ref")) == 2
    assert len(parsed.select(".footnote-backref")) == 2
    for link in parsed.select("a[href]"):
        target = str(link["href"])
        assert target.startswith("#") and parsed.find(id=target[1:])
    assert "[Image: Stamp]" in text
    assert "Payment[1] and delivery[1]." in text and "[1] See Appendix and invoice." in text


@pytest.mark.asyncio
async def test_static_and_animated_images_are_portable_and_offline() -> None:
    import asyncio

    from PIL import Image

    from tests.core.files.golden.network import untouched_endpoint

    def asset(image: Image.Image, fmt: str, **options) -> tuple[bytes, str]:
        buffer = BytesIO()
        image.save(buffer, format=fmt, **options)
        return buffer.getvalue(), "image/" + fmt.lower()

    exif = Image.Exif()
    exif[274] = 6
    first = Image.new("RGB", (8, 3), "red")
    second = Image.new("RGB", (8, 3), "blue")
    gif = asset(first, "GIF", save_all=True, append_images=[second], duration=100)
    logo = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12">'
        b'<rect width="5" height="5" fill="#336699"/></svg>'
    )
    media = {
        "platform-file:vector": (logo, "image/svg+xml"),
        "platform-file:photo": asset(first, "JPEG", exif=exif),
        "platform-file:transparent": asset(Image.new("RGBA", (7, 7), (30, 60, 90, 64)), "PNG"),
        "platform-file:animation": gif,
    }
    markdown = "\n\n".join(f"![Figure]({uri})" for uri in media)
    writer = FileWriter(media=media)
    async with untouched_endpoint() as host:
        external = f'<image href="{host}/logo.png"/>'.encode()
        unsafe = logo.replace(b"</svg>", external + b"</svg>")
        with pytest.raises(FileWriteError, match="safely"):
            _ = await asyncio.to_thread(
                FileWriter(media={"platform-file:external": (unsafe, "image/svg+xml")}).build_bytes,
                "![](platform-file:external)", "external.html", content_mode="markdown",
            )
        html = writer.build_bytes(markdown, "figures.html", content_mode="markdown")
        assert not html.warnings and base64.b64encode(gif[0]) in html.data
        assert b"<svg" not in html.data
        document = writer.build_bytes(markdown, "figures.docx", content_mode="markdown")
    assert len(document.warnings) == 1 and "первый кадр" in document.warnings[0]
    with zipfile.ZipFile(BytesIO(document.data)) as archive:
        illustrations = [
            Image.open(BytesIO(archive.read(name))) for name in archive.namelist() if name.startswith("word/media/")
        ]
        vector, photo, transparent, frame = illustrations
        assert vector.getpixel((2, 2)) == (51, 102, 153, 255)
        assert photo.size == (3, 8)
        assert transparent.getpixel((1, 1)) == (30, 60, 90, 64)
        assert frame.getpixel((1, 1)) == (255, 0, 0, 255)
    assert media["platform-file:vector"][0] == logo and media["platform-file:animation"] == gif
