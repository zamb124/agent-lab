"""FileWriter конвертирует Markdown с двумя JPEG через настоящий HTTP и редиректы.

Каждый тест владеет маршрутом на сервере своего воркера. Для MD и TXT
сохраняются исходные ссылки без обращения к сети.
"""

from __future__ import annotations

import asyncio
import re
import zipfile
from collections.abc import Iterator
from io import BytesIO

import pytest
from fastapi import FastAPI, Response
from fastapi.responses import RedirectResponse
from openpyxl import load_workbook

from core.files.writer import FileWriter
from core.files.writer.image_fetch import fetch_image_bytes
from core.files.writer.models import WriteOptions
from tests.core.files.corpus.manifest import CORPUS_DIR
from tests.core.files.file_writer_artifacts import overwrite_artifact
from tests.fixtures.emulators import EmulatorServer

pytestmark = [
    pytest.mark.integration,
    pytest.mark.network,
    pytest.mark.timeout(180, func_only=True),
]

_NETWORK_OPTS = WriteOptions(
    http_timeout_seconds=10.0,
    max_image_bytes=30 * 1024 * 1024,
)


_JPEG_FILES = (CORPUS_DIR / "img/example.jpg", CORPUS_DIR / "img/layout-parser-paper-fast.jpg")


@pytest.fixture
def image_urls(emulator_server: EmulatorServer) -> Iterator[tuple[str, str]]:
    app = FastAPI()

    @app.get("/photo/{index}")
    async def redirect(index: int) -> RedirectResponse:
        return RedirectResponse(f"{origin}/image/{index}.jpg", status_code=302)

    @app.get("/image/{index}.jpg")
    def image(index: int) -> Response:
        return Response(_JPEG_FILES[index].read_bytes(), media_type="image/jpeg")

    with emulator_server.serve(app) as origin:
        yield f"{origin}/photo/0", f"{origin}/photo/1"


def _count_data_uri_images(html: str) -> int:
    return len(re.findall(r"data:image/[^;]+;base64,", html, flags=re.IGNORECASE))


@pytest.fixture
def network_writer() -> FileWriter:
    return FileWriter(options=_NETWORK_OPTS)


async def test_http_redirects_return_exact_jpegs(image_urls: tuple[str, str]) -> None:
    for url, path in zip(image_urls, _JPEG_FILES, strict=True):
        body, mime = await fetch_image_bytes(
            url, max_bytes=_NETWORK_OPTS.max_image_bytes, timeout_seconds=_NETWORK_OPTS.http_timeout_seconds,
        )
        assert mime == "image/jpeg"
        assert body.startswith(b"\xff\xd8\xff") and body == path.read_bytes()


async def test_html_embeds_both_http_images_as_data_uri(network_writer: FileWriter, image_urls: tuple[str, str]) -> None:
    md = (
        "# Отчёт\n\n"
        f"Первое фото:\n\n![]({image_urls[0]})\n\n"
        f"Второе фото:\n\n![]({image_urls[1]})\n\n"
        "Конец."
    )
    result = await asyncio.to_thread(network_writer.build_bytes, md, "report.html", content_mode="markdown")
    _ = overwrite_artifact("network_report.html", result.data)
    assert result.content_type.startswith("text/html")
    html = result.data.decode("utf-8")
    assert "Отчёт" in html and "Конец." in html
    n = _count_data_uri_images(html)
    assert n >= 2, f"ожидались минимум 2 data:image в HTML, найдено {n}"


async def test_docx_contains_both_images_in_word_media(network_writer: FileWriter, image_urls: tuple[str, str]) -> None:
    md = (
        "Введение\n\n"
        f"![]({image_urls[0]})\n\n"
        "Раздел 2\n\n"
        f"![]({image_urls[1]})\n\n"
        "Заключение."
    )
    result = await asyncio.to_thread(network_writer.build_bytes, md, "doc.docx", content_mode="markdown")
    _ = overwrite_artifact("network_doc.docx", result.data)
    assert "wordprocessingml" in result.content_type
    zf = zipfile.ZipFile(BytesIO(result.data))
    media = [n for n in zf.namelist() if n.startswith("word/media/")]
    assert len(media) >= 2, f"ожидались минимум 2 файла в word/media/, получено {media}"
    doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert "Введение" in doc_xml and "Заключение" in doc_xml


async def test_xlsx_table_text_and_both_http_images(network_writer: FileWriter, image_urls: tuple[str, str]) -> None:
    md = (
        "Заголовок отчёта\n\n"
        "| Колонка | Значение |\n"
        "|---------|----------|\n"
        "| alpha   | 100      |\n"
        "| beta    | 200      |\n\n"
        f"Снимок A:\n\n![]({image_urls[0]})\n\n"
        f"Снимок B:\n\n![]({image_urls[1]})\n\n"
        "Итог: ок."
    )
    result = await asyncio.to_thread(network_writer.build_bytes, md, "book.xlsx", content_mode="markdown")
    _ = overwrite_artifact("network_book.xlsx", result.data)
    assert "spreadsheetml" in result.content_type
    zf = zipfile.ZipFile(BytesIO(result.data))
    media = [n for n in zf.namelist() if n.startswith("xl/media/")]
    assert len(media) >= 2, f"ожидались минимум 2 в xl/media/, получено {media}"
    wb = load_workbook(BytesIO(result.data), read_only=True, data_only=True)
    ws = wb.active
    assert ws is not None
    flat = " ".join(
        str(c.value)
        for row in ws.iter_rows()
        for c in row
        if c.value is not None
    )
    wb.close()
    assert "alpha" in flat and "Заголовок отчёта" in flat


async def test_pdf_larger_with_http_image_than_text_only(network_writer: FileWriter, image_urls: tuple[str, str]) -> None:
    plain = await asyncio.to_thread(
        network_writer.build_bytes,
        "# Только текст\n\nАбзац один. Абзац два.",
        "plain.pdf",
        content_mode="markdown",
    )
    with_img = await asyncio.to_thread(
        network_writer.build_bytes,
        f"# С картинкой\n\n![]({image_urls[0]})\n\nПодпись.",
        "with_img.pdf",
        content_mode="markdown",
    )
    _ = overwrite_artifact("network_plain.pdf", plain.data)
    _ = overwrite_artifact("network_with_image.pdf", with_img.data)
    assert plain.data[:5] == b"%PDF-"
    assert with_img.data[:5] == b"%PDF-"
    assert len(with_img.data) > len(plain.data) + 800, (
        "PDF с реальной картинкой должен быть заметно больше текстового"
    )


# Literal URLs are only data here. Neither text writer should fetch an image.
IMG_HTTP_JPEG_1 = "https://example.invalid/first.jpg"
IMG_HTTP_JPEG_2 = "https://example.invalid/second.jpg"


def test_md_file_preserves_markdown_and_both_image_urls(network_writer: FileWriter) -> None:
    """Для .md конвертация не тянет байты по URL — в файле остаются исходные ссылки."""
    md = (
        f"# Заметка\n\n![]({IMG_HTTP_JPEG_1})\n\nещё\n\n![]({IMG_HTTP_JPEG_2})\n"
    )
    result = network_writer.build_bytes(md, "notes.md", content_mode="markdown")
    _ = overwrite_artifact("network_notes.md", result.data)
    text = result.data.decode("utf-8")
    assert IMG_HTTP_JPEG_1 in text and IMG_HTTP_JPEG_2 in text
    assert f"![]({IMG_HTTP_JPEG_1})" in text


def test_txt_file_preserves_markdown_and_both_image_urls(network_writer: FileWriter) -> None:
    md = (
        f"Заголовок\n\n![]({IMG_HTTP_JPEG_1})\n\nТекст\n\n![]({IMG_HTTP_JPEG_2})\n"
    )
    result = network_writer.build_bytes(md, "export.txt", content_mode="markdown")
    _ = overwrite_artifact("network_export.txt", result.data)
    text = result.data.decode("utf-8")
    assert IMG_HTTP_JPEG_1 in text and IMG_HTTP_JPEG_2 in text


async def test_pdf_contains_both_http_images(network_writer: FileWriter, image_urls: tuple[str, str]) -> None:
    """PDF с двумя внешними картинками — размер и валидный заголовок."""
    md = (
        f"![]({image_urls[0]})\n\n"
        f"![]({image_urls[1]})"
    )
    one = await asyncio.to_thread(
        network_writer.build_bytes,
        f"![]({image_urls[0]})",
        "one.pdf",
        content_mode="markdown",
    )
    two = await asyncio.to_thread(network_writer.build_bytes, md, "two.pdf", content_mode="markdown")
    _ = overwrite_artifact("network_one_image.pdf", one.data)
    _ = overwrite_artifact("network_two_images.pdf", two.data)
    assert two.data[:5] == b"%PDF-"
    assert len(two.data) > len(one.data) + 400, "две картинки дают больший PDF чем одна"
