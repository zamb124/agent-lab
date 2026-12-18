"""FileWriter: markdown и прочие режимы в байты целевого файла."""

from __future__ import annotations

import asyncio
import base64
import binascii
import codecs
import json
import mimetypes
import re
from collections.abc import Awaitable, Callable, Iterable, Iterator, Sequence
from io import BytesIO
from pathlib import Path
from typing import ClassVar, Protocol
from zipfile import ZipFile

from docx import Document
from docx.enum.dml import MSO_THEME_COLOR_INDEX
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches
from docx.text.paragraph import Paragraph as WordParagraph
from markdown_it.renderer import RendererHTML
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.utils.cell import get_column_letter
from openpyxl.utils.units import DEFAULT_ROW_HEIGHT
from openpyxl.workbook import Workbook
from PIL import Image as PILImage
from PIL import ImageOps, UnidentifiedImageError
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Emu, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.platypus import Image as RLImage

from core.files.checksum import compute_content_checksum_sha256
from core.files.create_spec import FileCreateSpec, FilePostCreate
from core.files.markdown import markdown_parser, portable_tokens, rewrite_image_paths, visible_text
from core.files.models import FileRecord
from core.files.reader.exceptions import FileReadError
from core.files.reader.vision import is_animated_image, svg_png
from core.files.service import FilesService, GeneratedContent
from core.files.types import ext_to_category, ext_to_mime
from core.files.writer.content_kind import (
    SourceContent,
    classify_content,
    normalize_str_content,
)
from core.files.writer.exceptions import FileWriteError
from core.files.writer.image_fetch import fetch_url_bytes
from core.files.writer.md_parse import (
    MarkdownImageSegment,
    MarkdownInline,
    flatten_markdown_segments,
    image_source,
    image_tokens,
    image_width_px,
    word_paragraphs,
)
from core.files.writer.models import ContentKind, ContentMode, FileWriteResult, WriteOptions
from core.files.writer.pdf_unicode_font import register_pdf_unicode_font

DOCUMENT_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml"})
_CSS_PIXELS_PER_INCH = 96
_EMU_PER_PIXEL = Inches(1).emu // _CSS_PIXELS_PER_INCH
_POINTS_PER_PIXEL = inch / _CSS_PIXELS_PER_INCH
_FetchImage = Callable[[str], tuple[bytes, str | None]]
_SheetCell = str | tuple[str, list[XLImage]]

_WORD_INLINE = re.compile(
    r"`[^`\n]*`|(?<![!\\])\[([^\[\]\n]+)\]\((https?://[\w.-]+(?::\d+)?(?:[/?#][^\s()<>\\]*)?)\)"
)


class _WordElement(Protocol):
    def addnext(self, sibling: _WordElement, /) -> None: ...
    def append(self, child: _WordElement, /) -> None: ...
    def set(self, key: str, value: str, /) -> None: ...


def _wrap_word_link(run: _WordElement, link: _WordElement, relationship: str) -> None:
    link.set(qn("r:id"), relationship)
    run.addnext(link)
    link.append(run)


def _write_word_text(paragraph: WordParagraph, text: str, style: str) -> None:
    """Preserve literal code and make named web links editable Word hyperlinks."""
    if style == "No Spacing" or "](" not in text:
        _ = paragraph.add_run(text)
        return
    start = 0
    for match in _WORD_INLINE.finditer(text):
        if match[1] is None:
            continue
        if match.start() > start:
            _ = paragraph.add_run(text[start : match.start()])
        relationship = paragraph.part.relate_to(
            match[2], RELATIONSHIP_TYPE.HYPERLINK, is_external=True
        )
        link = parse_xml(f"<w:hyperlink {nsdecls('w', 'r')}/>")
        run = paragraph.add_run(match[1])
        run.font.color.theme_color = MSO_THEME_COLOR_INDEX.HYPERLINK
        run.underline = True
        _wrap_word_link(run.element, link, relationship)
        start = match.end()
    if start < len(text):
        _ = paragraph.add_run(text[start:])


class _WordAttributes(Protocol):
    def set(self, key: str, value: str, /) -> None: ...


class _WordTree(Protocol):
    def find(self, path: str, /) -> _WordAttributes | None: ...


def _set_word_attribute(tree: _WordTree, path: str, key: str, value: str) -> None:
    node = tree.find(path)
    if node is None:
        raise FileWriteError(f"DOCX template is missing {path}")
    node.set(key, value)


class FileWriter:
    """
    Сборка файла (build_bytes) и опционально загрузка в хранилище (write).
    """

    _process_files_service: ClassVar[FilesService | None] = None
    _process_default_spec: ClassVar[FileCreateSpec | None] = None

    @classmethod
    def configure_process_upload(
        cls,
        *,
        files_service: FilesService,
        default_spec: FileCreateSpec,
    ) -> None:
        cls._process_files_service = files_service
        cls._process_default_spec = default_spec

    def __init__(
        self,
        options: WriteOptions | None = None,
        *,
        files_service: FilesService | None = None,
        default_spec: FileCreateSpec | None = None,
        media: dict[str, tuple[bytes, str]] | None = None,
        before_upload: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._before_upload: Callable[[], Awaitable[None]] | None = before_upload
        self._media: dict[str, tuple[bytes, str]] | None = media
        self._default_options: WriteOptions = options or WriteOptions()
        resolved_files_service: FilesService | None
        resolved_default_spec: FileCreateSpec | None
        if files_service is None and default_spec is None:
            resolved_files_service = FileWriter._process_files_service
            resolved_default_spec = FileWriter._process_default_spec
        elif files_service is None or default_spec is None:
            raise ValueError(
                "files_service and default_spec must be set together in constructor, "
                + "or both omitted for process defaults from configure_process_upload"
            )
        else:
            resolved_files_service = files_service
            resolved_default_spec = default_spec
        self._files_service: FilesService | None = resolved_files_service
        self._default_spec: FileCreateSpec | None = resolved_default_spec

    def _opts(self, override: WriteOptions | None) -> WriteOptions:
        return override if override is not None else self._default_options

    def _fetcher(self, opts: WriteOptions, ext: str, warnings: list[str]) -> _FetchImage:
        def inner(url: str) -> tuple[bytes, str | None]:
            if self._media is not None or url.startswith("platform-file:"):
                if self._media is None or url not in self._media:
                    raise FileWriteError("Insert a permitted platform-file image")
                data, mime = self._media[url]
            else:
                data, mime = fetch_url_bytes(
                    url, max_bytes=opts.max_image_bytes, timeout_seconds=opts.http_timeout_seconds
                )
            if len(data) > opts.max_image_bytes:
                raise FileWriteError("Image size limit exceeded")
            try:
                if mime == "image/svg+xml":
                    data, mime = svg_png(data), "image/png"
                with PILImage.open(BytesIO(data)) as image:
                    detected = image.get_format_mimetype()
                    if detected not in DOCUMENT_IMAGE_TYPES:
                        raise FileWriteError("Unsupported image type")
                    animated = is_animated_image(image)
                    if animated and ext not in (".html", ".md.zip"):
                        message = "В статичном документе сохранён только первый кадр анимации."
                        if message not in warnings:
                            warnings.append(message)
                    elif image.getexif().get(274, 1) == 1:
                        if len(data) > opts.max_image_bytes:
                            raise FileWriteError("Image size limit exceeded")
                        return data, detected
                    image.seek(0)
                    buf = BytesIO()
                    ImageOps.exif_transpose(image).convert("RGBA").save(buf, format="PNG")
                    if buf.tell() > opts.max_image_bytes:
                        raise FileWriteError("Image size limit exceeded")
                    return buf.getvalue(), "image/png"
            except (FileReadError, UnidentifiedImageError, PILImage.DecompressionBombError) as exc:
                raise FileWriteError("Cannot embed this image safely") from exc

        return inner

    def build_bytes(
        self,
        content: SourceContent,
        original_name: str,
        *,
        content_mode: ContentMode = "auto",
        options: WriteOptions | None = None,
    ) -> FileWriteResult:
        opts = self._opts(options)
        ext, resolved = _target_format(content, original_name, content_mode)
        if resolved == "base64":
            return self._build_base64(content, ext)
        if resolved == "raw":
            return self._build_raw(content, ext, opts)
        if resolved == "markdown":
            text, _ = normalize_str_content(content, opts.text_encoding)
            return self._build_markdown_pipeline(text, ext, opts)
        raise FileWriteError(f"Unknown content_mode: {content_mode!r}")

    async def write(
        self,
        *,
        content: SourceContent | GeneratedContent,
        original_name: str,
        content_mode: ContentMode = "auto",
        public: bool = False,
        create_spec: FileCreateSpec | None = None,
        options: WriteOptions | None = None,
        warnings: list[str] | None = None,
    ) -> FileRecord:
        if self._files_service is None:
            raise FileWriteError(
                "write: files_service not configured — call FileWriter.configure_process_upload at startup"
            )
        spec = create_spec if create_spec is not None else self._default_spec
        if spec is None:
            raise FileWriteError("write: FileCreateSpec is required")
        post_create = spec.post_create or FilePostCreate()
        if post_create.is_public != public:
            spec = spec.model_copy(
                update={"post_create": post_create.model_copy(update={"is_public": public})}
            )
        if isinstance(content, GeneratedContent):
            if content_mode != "raw" or not Path(original_name).suffix:
                raise FileWriteError("Generated bytes require raw mode and a target extension")
            data = content
            mime = _mime_for_extension(Path(original_name).suffix.lower())
            checksum = None
        else:
            async def build() -> FileWriteResult:
                built = await asyncio.to_thread(
                    self.build_bytes, content, original_name, content_mode=content_mode, options=options
                )
                if warnings is not None:
                    warnings.extend(built.warnings)
                return built

            if spec.source_ref.delivery_id is None:
                built = await build()
                data, mime, checksum = built.data, built.content_type, built.checksum_sha256_hex
            else:
                async def render() -> bytes:
                    return (await build()).data

                payload = content.encode() if isinstance(content, str) else content
                identity = json.dumps([
                    compute_content_checksum_sha256(payload), isinstance(content, bytes), content_mode,
                    self._opts(options).model_dump(mode="json"), spec.metadata,
                    {uri: compute_content_checksum_sha256(raw) for uri, (raw, _) in (self._media or {}).items()},
                ], sort_keys=True, separators=(",", ":"))
                data = GeneratedContent(compute_content_checksum_sha256(identity.encode()), render)
                ext, mode = _target_format(content, original_name, content_mode)
                mime = _markdown_mime(ext, self._opts(options)) if mode == "markdown" else _mime_for_extension(ext)
                checksum = None
        return await self._files_service.create(
            spec,
            data,
            original_name=original_name,
            content_type=mime,
            content_sha256_hex=checksum,
            before_upload=self._before_upload,
        )

    def _build_base64(
        self,
        content: SourceContent,
        ext: str,
    ) -> FileWriteResult:
        if isinstance(content, bytes):
            raw_b = content
        else:
            compact = "".join(content.split())
            try:
                raw_b = base64.b64decode(compact, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise FileWriteError("Invalid base64 string") from exc
        mime = _mime_for_extension(ext)
        return FileWriteResult(
            data=raw_b,
            content_type=mime,
            conversion_applied=False,
            checksum_sha256_hex=compute_content_checksum_sha256(raw_b),
        )

    def _build_raw(
        self,
        content: SourceContent,
        ext: str,
        opts: WriteOptions,
    ) -> FileWriteResult:
        if isinstance(content, bytes):
            raw_b = content
        else:
            raw_b = content.encode(opts.text_encoding)
        mime = _mime_for_extension(ext)
        return FileWriteResult(
            data=raw_b,
            content_type=mime,
            conversion_applied=False,
            checksum_sha256_hex=compute_content_checksum_sha256(raw_b),
        )

    def _build_markdown_pipeline(
        self,
        md_text: str,
        ext: str,
        opts: WriteOptions,
    ) -> FileWriteResult:
        if ext in (".md", ".txt"):
            if ext == ".txt" and ("[" in md_text or "<" in md_text):
                md_text = visible_text(md_text, for_export=True)
            data = md_text.encode(opts.text_encoding)
            mime = _markdown_mime(ext, opts)
            return FileWriteResult(
                data=data,
                content_type=mime,
                conversion_applied=True,
                checksum_sha256_hex=compute_content_checksum_sha256(data),
            )
        writers = {
            ".html": self._md_to_html_bytes,
            ".md.zip": self._markdown_bundle,
            ".pdf": self._md_to_pdf_bytes,
            ".docx": self._md_to_docx_bytes,
            ".xlsx": self._md_to_xlsx_bytes,
            ".pptx": self._md_to_pptx_bytes,
        }
        writer = writers.get(ext)
        if writer is None:
            raise FileWriteError(
                f"Markdown conversion to format {ext!r} is not supported. "
                + f"Available: {', '.join(writers)}, .md, .txt"
            )
        warnings: list[str] = []
        data = writer(md_text, opts, self._fetcher(opts, ext, warnings))
        return FileWriteResult(
            data=data,
            warnings=warnings,
            content_type=_markdown_mime(ext, opts),
            conversion_applied=True,
            checksum_sha256_hex=compute_content_checksum_sha256(data),
        )

    @staticmethod
    def _markdown_bundle(md_text: str, _opts: WriteOptions, fetch: _FetchImage) -> bytes:
        """Offline CommonMark. Content addresses distinguish names and deduplicate identical bytes."""
        parser = markdown_parser(footnotes=True)
        sources = [image_source(token) for token in image_tokens(parser.parse(md_text))]
        replacements: dict[str, str] = {}
        assets: dict[str, bytes] = {}
        for src in dict.fromkeys(sources):
            if not src.startswith("platform-file:"):
                raise FileWriteError("Attach images before exporting Markdown")
            data, mime = fetch(src)
            suffix = mimetypes.guess_extension(mime or "")
            if not suffix:
                raise FileWriteError("Missing image MIME type")
            path = f"assets/{compute_content_checksum_sha256(data)}{suffix}"
            assets[path] = data
            replacements[src] = path
        portable = rewrite_image_paths(md_text, replacements)
        if (
            "platform-file:" in portable or "/files/download/" in portable
            or [image_source(t) for t in image_tokens(parser.parse(portable))] != [replacements[s] for s in sources]
        ):
            raise FileWriteError("Use inline image links and remove private links before export")
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr("index.md", portable.encode("utf-8"))
            for name, raw in assets.items():
                archive.writestr(name, raw)
        return output.getvalue()

    def _md_to_html_bytes(self, md_text: str, _opts: WriteOptions, fetch: _FetchImage) -> bytes:
        parser = markdown_parser(breaks=True, footnotes=True, anchors=True)
        tokens = portable_tokens(parser, md_text)
        for token in image_tokens(tokens):
            if width := image_width_px(token):
                token.attrSet("width", str(width))
            data, mime = fetch(image_source(token))
            if not mime:
                raise FileWriteError("Missing image MIME type")
            token.attrSet("src", f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}")
        renderer = parser.renderer
        if not isinstance(renderer, RendererHTML):
            raise FileWriteError("HTML renderer unavailable")
        embedded = renderer.render(tokens, parser.options, {})
        full = (
            '<!DOCTYPE html>\n<html><head><meta charset="utf-8"></head>'
            f"<body>\n{embedded}\n</body></html>"
        )
        return full.encode("utf-8")

    def _md_to_docx_bytes(self, md_text: str, opts: WriteOptions, fetch: _FetchImage) -> bytes:
        doc = Document()
        if opts.docx_language is not None:
            tag = {"ru": "ru-RU", "en": "en-US"}[opts.docx_language.value]
            doc.core_properties.language = tag
            _set_word_attribute(
                doc.styles.element, "{*}docDefaults/{*}rPrDefault/{*}rPr/{*}lang", qn("w:val"), tag,
            )
        def insert_picture(paragraph: WordParagraph, image: MarkdownImageSegment, available: float) -> None:
            data, _mime = fetch(image["url"])
            pixels = image["width_px"]
            width = pixels / _CSS_PIXELS_PER_INCH if pixels else opts.docx_image_width_inches
            run = paragraph.add_run()
            _ = run.add_picture(BytesIO(data), width=Inches(min(width, available)))
            _set_word_attribute(run.element, ".//" + qn("wp:docPr"), "descr", image["alt"])

        page = doc.sections[0]
        available_width = opts.docx_image_width_inches
        if page.page_width and page.left_margin is not None and page.right_margin is not None:
            available_width = page.page_width.inches - page.left_margin.inches - page.right_margin.inches
        for seg in flatten_markdown_segments(md_text):
            if seg["kind"] == "text":
                for line, style in word_paragraphs(seg["raw"]):
                    _write_word_text(doc.add_paragraph(style=style), line, style)
            elif seg["kind"] == "table":
                grid = seg["rows"]
                ncols = max(len(r) for r in grid)
                table = doc.add_table(rows=len(grid), cols=ncols)
                table.style = "Table Grid"
                for ri, row in enumerate(grid):
                    for ci, content in enumerate(row):
                        cell = table.rows[ri].cells[ci]
                        paragraph = cell.paragraphs[0]
                        available = cell.width.inches if cell.width is not None else available_width / ncols
                        for part in content:
                            if part["kind"] == "text":
                                _ = paragraph.add_run(part["raw"])
                            else:
                                insert_picture(paragraph, part, max(0.1, available - 0.2))
                                if part is not content[-1]:
                                    paragraph.add_run().add_break()
            elif seg["kind"] == "image":
                insert_picture(doc.add_paragraph(), seg, available_width)
        bio = BytesIO()
        doc.save(bio)
        return bio.getvalue()

    @staticmethod
    def build_spreadsheet(rows: Iterable[Sequence[_SheetCell]]) -> bytes:
        """Write literal text, including formula-like input, without silent cell truncation."""
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        for row_idx, row in enumerate(rows, start=1):
            if row_idx > 1_048_576 or len(row) > 16_384:
                raise FileWriteError("XLSX worksheet size exceeded")
            row_height = 0.0
            for column, content in enumerate(row, start=1):
                value, pictures = (content, []) if isinstance(content, str) else content
                if len(value) > 32_767:
                    raise FileWriteError("XLSX cell exceeds 32767 characters")
                cell = ws.cell(row=row_idx, column=column, value=value)
                cell.data_type = "s"
                if not pictures:
                    continue
                # Excel rows are limited to 409 points. Stack images above the caption.
                available = 409 - DEFAULT_ROW_HEIGHT
                factor = min(1.0, available / (_POINTS_PER_PIXEL * sum(img.height for img in pictures)))
                offset = 0
                dimension = ws.column_dimensions[get_column_letter(column)]
                for picture in pictures:
                    width = max(1, round(picture.width * factor))
                    height = max(1, round(picture.height * factor))
                    picture.anchor = OneCellAnchor(
                        _from=AnchorMarker(col=column - 1, row=row_idx - 1, rowOff=offset * _EMU_PER_PIXEL),
                        ext=XDRPositiveSize2D(width * _EMU_PER_PIXEL, height * _EMU_PER_PIXEL),
                    )
                    ws.add_image(picture)
                    # Column width uses the default font's digit advance (7px at 96dpi).
                    dimension.width = max(dimension.width, width / 7 + 1)
                    offset += height
                row_height = max(row_height, offset * _POINTS_PER_PIXEL + DEFAULT_ROW_HEIGHT)
            if row_height:
                ws.row_dimensions[row_idx].height = min(row_height, 409)
        bio = BytesIO()
        wb.save(bio)
        return bio.getvalue()

    def _md_to_xlsx_bytes(self, md_text: str, _opts: WriteOptions, fetch: _FetchImage) -> bytes:

        def sheet_cell(parts: list[MarkdownInline]) -> _SheetCell:
            text = ""
            pictures: list[XLImage] = []
            for part in parts:
                if part["kind"] == "text":
                    text += part["raw"]
                    continue
                data, _mime = fetch(part["url"])
                image = XLImage(BytesIO(data))
                if width := part["width_px"]:
                    image.height = max(1, round(image.height * width / image.width))
                    image.width = width
                pictures.append(image)
            return (text, pictures) if pictures else text

        def rows() -> Iterator[Sequence[_SheetCell]]:
            for seg in flatten_markdown_segments(md_text):
                if seg["kind"] == "text":
                    for block in seg["raw"].split("\n\n"):
                        if line := block.strip():
                            yield [line]
                elif seg["kind"] == "table":
                    for row in seg["rows"]:
                        yield [sheet_cell(cell) for cell in row]
                    yield []
                elif seg["kind"] == "image":
                    yield [sheet_cell([seg])]

        return self.build_spreadsheet(rows())

    def _md_to_pptx_bytes(self, md_text: str, _opts: WriteOptions, fetch: _FetchImage) -> bytes:
        """Preserve block order and editable text, keeping each illustration on its own slide."""
        deck = Presentation()
        height = deck.slide_height
        if not height:
            raise FileWriteError("Presentation template has no slide dimensions")
        width = Emu(round(height * 16 / 9))
        deck.slide_width = width
        blank = min(deck.slide_layouts, key=lambda layout: len(layout.placeholders))
        margin = Emu(min(width, height) // 15)
        body_width = Emu(width - 2 * margin)
        body_height = Emu(height - 2 * margin)
        for segment in flatten_markdown_segments(md_text):
            shapes = deck.slides.add_slide(blank).shapes
            if segment["kind"] == "table":
                rows = segment["rows"]
                table = shapes.add_table(
                    len(rows), len(rows[0]), margin, margin, body_width, body_height
                ).table
                for ri, row in enumerate(rows):
                    for ci, cell in enumerate(row):
                        if any(part["kind"] == "image" for part in cell):
                            raise FileWriteError("Place presentation images outside table cells")
                        table.cell(ri, ci).text = "".join(
                            part["raw"] for part in cell if part["kind"] == "text"
                        )
                continue
            if segment["kind"] == "image":
                raw, _mime = fetch(segment["url"])
                with PILImage.open(BytesIO(raw)) as source:
                    iw, ih = source.size
                caption_height = Emu(body_height // 6 if segment["alt"] else 0)
                available = body_height - caption_height
                requested = segment["width_px"]
                limit = requested * _EMU_PER_PIXEL if requested else body_width
                ratio = min(body_width / iw, available / ih, limit / iw)
                w, h = Emu(round(iw * ratio)), Emu(round(ih * ratio))
                _ = shapes.add_picture(
                    BytesIO(raw), Emu((width - w) // 2), Emu(margin + (available - h) // 2), w, h
                )
                if not segment["alt"]:
                    continue
                text = segment["alt"]
                top, area = Emu(margin + available), caption_height
            else:
                text = visible_text(segment["raw"])
                top, area = margin, body_height
            frame = shapes.add_textbox(margin, top, body_width, area).text_frame
            frame.text = text
            frame.word_wrap = True
            frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
            for paragraph in frame.paragraphs:
                paragraph.font.size = Pt(24)
        if not len(deck.slides):
            raise FileWriteError("Presentation requires at least one block")
        stream = BytesIO()
        deck.save(stream)
        return stream.getvalue()

    def _md_to_pdf_bytes(self, md_text: str, opts: WriteOptions, fetch: _FetchImage) -> bytes:
        font_name = register_pdf_unicode_font()
        styles = getSampleStyleSheet()
        normal = ParagraphStyle(
            name="WriterPdfBody",
            parent=styles["Normal"],
            fontName=font_name,
            fontSize=10,
            leading=12,
        )
        story: list[Flowable] = []
        max_w = opts.pdf_max_image_width_pt

        def picture(item: MarkdownImageSegment, width: float) -> RLImage:
            data, _mime = fetch(item["url"])
            with PILImage.open(BytesIO(data)) as image:
                iw, ih = image.size
            pixels = item["width_px"]
            requested = pixels * inch / _CSS_PIXELS_PER_INCH if pixels else iw
            scale = min(max_w / iw, width / iw, (A4[1] / 2) / ih, requested / iw)
            return RLImage(BytesIO(data), width=iw * scale, height=ih * scale)

        def render_cell(parts: list[MarkdownInline], width: float) -> list[Flowable]:
            blocks: list[Flowable] = []
            for part in parts:
                if blocks:
                    blocks.append(Spacer(1, normal.leading / 3))
                if part["kind"] == "text":
                    blocks.append(Paragraph(_escape_reportlab_text(part["raw"]), normal))
                else:
                    blocks.append(picture(part, width))
            return blocks

        bio = BytesIO()
        doc = SimpleDocTemplate(bio, pagesize=A4)
        segments = flatten_markdown_segments(md_text)
        if not segments:
            story.append(Paragraph(" ", normal))

        for seg in segments:
            if seg["kind"] == "text":
                for block in seg["raw"].split("\n\n"):
                    line = block.strip()
                    if line:
                        story.append(Paragraph(_escape_reportlab_text(line), normal))
                        story.append(Spacer(1, 0.15 * inch))
            elif seg["kind"] == "table":
                columns = max(len(row) for row in seg["rows"])
                # Default ReportLab frame and table cells have 6pt padding per side.
                column_width = (doc.width - 12) / columns
                if column_width <= 12:
                    raise FileWriteError("Too many columns for the PDF page")
                grid = [
                    [render_cell(cell, column_width - 12) for cell in row] for row in seg["rows"]
                ]
                t = Table(grid, colWidths=[column_width] * columns, repeatRows=1)
                t.setStyle(
                    TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                        ]
                    )
                )
                story.append(t)
                story.append(Spacer(1, 0.2 * inch))
            elif seg["kind"] == "image":
                story.append(picture(seg, max_w))
                story.append(Spacer(1, 0.2 * inch))

        doc.build(story)
        return bio.getvalue()


def _target_format(content: SourceContent, original_name: str, mode: ContentMode) -> tuple[str, ContentMode]:
    name = original_name.strip()
    ext = Path(name).suffix.lower()
    if not ext:
        raise FileWriteError(f"original_name must include the target file extension, got: {original_name!r}")
    if name.lower().endswith(".md.zip") and mode in ("markdown", "auto") and isinstance(content, str):
        return ".md.zip", "markdown"
    if mode == "auto":
        markdown = isinstance(content, str) and classify_content(content) == ContentKind.MARKDOWN
        mode = "markdown" if markdown else "raw"
    return ext, mode


def _markdown_mime(ext: str, opts: WriteOptions) -> str:
    if ext == ".html":
        return "text/html; charset=utf-8"
    if ext == ".md":
        return "text/markdown"
    if ext == ".txt":
        return f"text/plain; charset={codecs.lookup(opts.text_encoding).name}"
    return _mime_for_extension(ext)


def _mime_for_extension(ext: str) -> str:
    mime, _ = mimetypes.guess_type(f"name{ext}")
    if mime:
        return mime
    if ext_to_category(ext) is not None:
        return ext_to_mime(ext)
    raise FileWriteError(f"Failed to map MIME type for extension {ext!r}")


def _escape_reportlab_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
