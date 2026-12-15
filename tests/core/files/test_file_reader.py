"""Тесты FileReader на реальных байтах/файлах."""

from __future__ import annotations

import base64

import pymupdf
import pytest
import unstructured  # noqa: F401

from core.files.checksum import compute_content_checksum_sha256
from core.files.reader import FileReader, FileReadError, ReadFileArgs
from core.files.reader.models import FileReadKind, ReadLane


@pytest.mark.asyncio
async def test_read_bytes_text(tmp_path) -> None:
    raw = "строка utf-8".encode("utf-8")
    reader = FileReader()
    res = await reader.read(raw, ReadFileArgs(), file_name="x.txt")
    assert res.kind == FileReadKind.TEXT
    assert res.page_layout.pages_total == 1
    assert len(res.pages) == 1
    assert res.pages[0].text == "строка utf-8"
    assert res.source_checksum == compute_content_checksum_sha256(raw)


@pytest.mark.asyncio
async def test_read_path_text_stable_checksum(tmp_path) -> None:
    path = tmp_path / "note.txt"
    path.write_text("alpha\nbeta", encoding="utf-8")
    data = path.read_bytes()
    reader = FileReader()
    res = await reader.read(path, ReadFileArgs())
    assert res.source_checksum == compute_content_checksum_sha256(data)
    assert res.page_layout.pages_total == len(res.pages)


@pytest.mark.asyncio
async def test_read_pdf_extracts_text(tmp_path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    _ = page.insert_text((72, 72), "MarkerPDF123")
    out = tmp_path / "t.pdf"
    doc.save(out)
    doc.close()

    reader = FileReader()
    res = await reader.read(out, ReadFileArgs())
    assert res.kind == FileReadKind.PDF
    assert len(res.pages) >= 1
    joined = "\n".join(p.text for p in res.pages)
    assert "MarkerPDF123" in joined


@pytest.mark.asyncio
async def test_read_bytes_requires_name() -> None:
    reader = FileReader()
    with pytest.raises(ValueError, match="file_name"):
        await reader.read(b"x", ReadFileArgs())


@pytest.mark.asyncio
async def test_unknown_empty_raises() -> None:
    reader = FileReader()
    with pytest.raises(FileReadError):
        await reader.read(
            b"\x00\x01\x02\xff",
            ReadFileArgs(), file_name="blob.xyzunknownext123",
        )


@pytest.mark.asyncio
async def test_read_csv_as_text(tmp_path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("a,b\n1,2", encoding="utf-8")
    reader = FileReader()
    res = await reader.read(path, ReadFileArgs())
    assert res.kind == FileReadKind.TEXT
    assert "a,b" in res.pages[0].text


@pytest.mark.asyncio
async def test_read_html_as_markdown_with_trafilatura() -> None:
    html = """
    <html>
      <body>
        <main>
          <h1>Главный заголовок</h1>
          <p>Полезный текст для индексации.</p>
          <a href="https://example.com/source">Источник</a>
        </main>
      </body>
    </html>
    """.strip().encode("utf-8")
    reader = FileReader()
    res = await reader.read(html, ReadFileArgs(), file_name="page.html")
    assert res.kind == FileReadKind.HTML
    body = res.pages[0].text
    assert "Главный заголовок" in body
    assert "Полезный текст для индексации." in body
    assert "Источник" in body


@pytest.mark.asyncio
async def test_read_eml_via_unstructured_office_path() -> None:
    raw = (
        b"From: a@b.c\r\nTo: d@e.f\r\nSubject: X\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"LineOneUnstructured\r\nLineTwo\r\n"
    )
    reader = FileReader()
    res = await reader.read(raw, ReadFileArgs(), file_name="mail.eml")
    assert res.kind == FileReadKind.OFFICE
    joined = "\n".join(p.text for p in res.pages)
    assert "LineOneUnstructured" in joined


def test_recognize_file_type_pdf_sniff_overrides_extension() -> None:
    reader = FileReader()
    pdf_head = b"%PDF-1.4\n%..."
    info = reader.recognize_file_type(file_name="wrong.txt", head=pdf_head)
    assert info.detected_kind == FileReadKind.PDF


def test_recognize_file_type_html_by_extension_and_mime() -> None:
    reader = FileReader()
    assert reader.recognize_file_type(file_name="a.htm").detected_kind == FileReadKind.HTML
    assert reader.recognize_file_type(file_name="dir/page.html").detected_kind == FileReadKind.HTML
    from tests.core.files.corpus.manifest import CORPUS_DIR

    html_path = CORPUS_DIR / "fake-html.html"
    head = html_path.read_bytes()[:8192]
    by_extension = reader.recognize_file_type(file_name=html_path.name, head=head)
    assert by_extension.detected_kind == FileReadKind.HTML


@pytest.mark.asyncio
async def test_read_image_empty_vision_prompt_stays_unrecognized(tmp_path) -> None:
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    path = tmp_path / "x.png"
    path.write_bytes(png)
    result = await FileReader().read(path, ReadFileArgs(vision_prompt=""))
    assert result.read_lane == ReadLane.TEXT
    assert result.kind == FileReadKind.IMAGE


@pytest.mark.asyncio
async def test_read_accepts_file_entry_dict(tmp_path) -> None:
    path = tmp_path / "a.txt"
    path.write_text("hello", encoding="utf-8")
    reader = FileReader()
    res = await reader.read(
        {
            "original_name": "a.txt",
            "url": str(path),
            "content_type": "text/plain",
            "file_size": path.stat().st_size,
        }, ReadFileArgs(),
    )
    assert "hello" in res.pages[0].text


@pytest.mark.asyncio
async def test_mislabeled_docx_with_plain_text_fallback() -> None:
    text = "Привет! Это произвольный текст для демонстрации."
    raw = text.encode("utf-8")
    reader = FileReader()
    result = await reader.read(raw, ReadFileArgs(), file_name="demo.docx")
    assert result.kind == FileReadKind.TEXT
    assert result.pages[0].text == text
    assert result.warnings
    assert "прочитано как текст" in result.warnings[0]
    assert "office" in result.warnings[0]
