"""Оркестратор чтения файлов: FileReader.read -> FileExtract; read_raw_bytes -> FileReadResult (internal)."""

from __future__ import annotations

import asyncio
import base64
import mimetypes
import re
import shutil
import subprocess
import tempfile
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.message import Message as EmailMessage
from email.message import MIMEPart
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    BinaryIO,
    ClassVar,
    Literal,
    Protocol,
    TypeIs,
)
from xml.etree import ElementTree

from a2a.types import Message, Part, Role
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives.serialization import pkcs7
from pydantic import TypeAdapter

from core.ai.runtime import resolve_vision_ai_model
from core.config import get_settings
from core.context import get_context
from core.data_tables.sqlite_format import summarize_sqlite_bytes
from core.files.audio_probe import MediaProbe, probe_media
from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import FileRef, FileRefSource, file_id_from_download_url
from core.files.media.audio_extract import audio_clip, video_frame
from core.files.media.transcriber import MediaTranscriber
from core.files.models import FileRecord
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from core.files.reader.archive import ArchiveBudget, office_units, opendocument_units
from core.files.reader.exceptions import FileReadError
from core.files.reader.markdown import markdown_table
from core.files.reader.models import (
    CompressionMode,
    ExtractBlock,
    ExtractBlockKind,
    FileReadKind,
    FileReadResult,
    FileTypeInfo,
    PageLayout,
    PageLayoutKind,
    ReadAsset,
    ReadAssetKind,
    ReadOptions,
    ReadPage,
    default_page_label,
)
from core.files.reader.mupdf import FitzModule, PdfDocument, PdfPage, PdfTable, renderer
from core.files.reader.vision import prepare_visual_payload
from core.files.reader.word import read_word
from core.files.service import FilesService
from core.files.storage import FileStorage
from core.files.types import FileCategory, extensions_for
from core.http import get_httpx_client
from core.imports import lazy_module, module_sdk, typed_view
from core.text_transforms import TextTransformService
from core.tracing import attributes as tattr
from core.tracing.operation_span import traced_operation
from core.types import JsonObject, JsonValue

if TYPE_CHECKING:
    import bs4
    import charset_normalizer
    import ebooklib
    import extract_msg
    import olefile
    import pptx
    import trafilatura
    import xlrd
    from ebooklib import epub
    from pptx.enum import shapes as pptx_enum_shapes
    from pymupdf import mupdf as pymupdf_lowlevel
    from striprtf import striprtf
    from unstructured.partition import auto as unstructured_auto
else:
    # Тяжёлые парсеры форматов (~50+Mi RSS): импорт при первом обращении
    # к атрибуту — сервисы без file-reading не платят за них на старте.
    bs4 = lazy_module("bs4")
    charset_normalizer = lazy_module("charset_normalizer")
    ebooklib = lazy_module("ebooklib")
    extract_msg = lazy_module("extract_msg")
    olefile = lazy_module("olefile")
    pptx = lazy_module("pptx")
    pymupdf_lowlevel = lazy_module("pymupdf.mupdf")
    pptx_enum_shapes = lazy_module("pptx.enum.shapes")
    striprtf = lazy_module("striprtf.striprtf")
    trafilatura = lazy_module("trafilatura")
    unstructured_auto = lazy_module("unstructured.partition.auto")
    xlrd = lazy_module("xlrd")
    epub = lazy_module("ebooklib.epub")


SourceInput = Path | str | bytes


class _BytesReader(Protocol):
    def read(self, size: int = -1, /) -> bytes: ...


class _EmailContentMessage(Protocol):
    def get_content(self) -> bytes | str | None: ...


def _email_get_content(message: _EmailContentMessage) -> bytes | str | None:
    return message.get_content()


class _OleFileObject(Protocol):
    def exists(self, filename: str) -> bool: ...
    def openstream(self, filename: str) -> _BytesReader: ...
    def close(self) -> None: ...


class _OleFileModule(Protocol):
    def isOleFile(self, filename: BinaryIO) -> bool: ...
    def OleFileIO(self, filename: BinaryIO) -> _OleFileObject: ...


class _UnstructuredMetadata(Protocol):
    page_number: int | float | str | None
    page_name: str | None


class _UnstructuredElement(Protocol):
    category: str
    metadata: _UnstructuredMetadata | None


class _UnstructuredPartition(Protocol):
    def __call__(
        self,
        *,
        file: BinaryIO,
        metadata_filename: str,
        languages: list[str],
    ) -> Iterable[_UnstructuredElement]: ...


class _PptxRun(Protocol):
    text: str


class _PptxParagraph(Protocol):
    runs: Iterable[_PptxRun]


class _PptxTextFrame(Protocol):
    paragraphs: Iterable[_PptxParagraph]


class _PptxCell(Protocol):
    text: str


class _PptxRow(Protocol):
    cells: Iterable[_PptxCell]


class _PptxTable(Protocol):
    rows: Iterable[_PptxRow]


class _PptxImage(Protocol):
    blob: bytes
    content_type: str


class _PptxShape(Protocol):
    has_text_frame: bool
    text_frame: _PptxTextFrame
    has_table: bool
    table: _PptxTable
    shape_type: pptx_enum_shapes.MSO_SHAPE_TYPE
    image: _PptxImage


class _PptxSlide(Protocol):
    shapes: Iterable[_PptxShape]


class _PptxPresentation(Protocol):
    slides: Iterable[_PptxSlide]


class _PptxPresentationFactory(Protocol):
    def __call__(self, file: BinaryIO) -> _PptxPresentation: ...


class _EpubItem(Protocol):
    def get_content(self) -> bytes: ...


class _EpubBook(Protocol):
    def get_items_of_type(self, item_type: int) -> Iterable[_EpubItem]: ...


class _EpubModule(Protocol):
    def read_epub(self, name: str) -> _EpubBook: ...


class _EbooklibModule(Protocol):
    ITEM_DOCUMENT: int


class _MsgFile(Protocol):
    subject: str | datetime | None
    sender: str | datetime | None
    to: str | datetime | None
    cc: str | datetime | None
    date: str | datetime | None
    body: str | datetime | None

    def close(self) -> None: ...


class _ExtractMsgModule(Protocol):
    def openMsg(self, path: str) -> _MsgFile: ...


def is_file_ref_source(source: SourceInput | FileRefSource) -> TypeIs[FileRefSource]:
    if isinstance(source, (FileRef, FileRecord)):
        return True
    if isinstance(source, Mapping):
        file_id = source.get("file_id")
        url = source.get("url")
        if (isinstance(file_id, str) and file_id.strip()) or (isinstance(url, str) and url.strip()):
            return True
        raise TypeError("If source is a dict, provide a non-empty file_id or url")
    return False


async def _read_local_file_bytes(path: Path) -> bytes:
    def _read() -> bytes:
        return path.read_bytes()

    return await asyncio.to_thread(_read)


async def _read_http_bytes(url: str) -> bytes:
    async with get_httpx_client(timeout=120.0) as client:
        response = await client.get(url)
    _ = response.raise_for_status()
    return response.content


def _s3_error_code(exc: Exception) -> str | None:
    if not isinstance(exc, ClientError):
        return None
    return exc.response["Error"]["Code"]


async def _read_stored_file_by_id(file_id: str) -> tuple[bytes, str]:
    storage = FileStorage()
    record = await storage.get(file_id)
    if record is None:
        raise FileReadError(f"File not found in storage: {file_id}")
    s3_key = record.s3_key
    if record.storage_id != "" and s3_key != "":
        if record.company_id is None or record.company_id == "":
            raise FileReadError(f"File has no company: {file_id}")
        try:
            handle = await FileGate().open_record(
                record,
                SystemPrincipal(company_id=record.company_id),
            )
            raw = await handle.read_bytes()
        except Exception as exc:
            code = _s3_error_code(exc)
            if code is None:
                raise
            if code in ("NoSuchKey", "404", "NotFound"):
                raise FileReadError(
                    "File not found in storage: metadata exists, object is missing "
                    + "(bucket cleanup, environment change, or stale identifier). "
                    + f"file_id={file_id}"
                ) from exc
            raise FileReadError(
                f"Object storage error while reading the file (code {code}): {file_id}"
            ) from exc
        return raw, record.original_name
    storage_url = record.storage_url
    if storage_url is not None and storage_url.startswith(("http://", "https://")):
        raw = await _read_http_bytes(storage_url)
        return raw, record.original_name
    raise FileReadError(f"File source is not configured: {file_id}")


async def read_stored_file_by_id(file_id: str) -> tuple[bytes, str]:
    """Read a stored file by id and return raw bytes with the original file name."""
    return await _read_stored_file_by_id(file_id)


_TEXT_EXTENSIONS = extensions_for(FileCategory.TEXT, FileCategory.VIZ)
_DATA_TABLE_EXTENSIONS = extensions_for(FileCategory.DATA_TABLE)
_SPREADSHEET_EXTENSIONS = extensions_for(FileCategory.SPREADSHEET)
_OFFICE_EXTENSIONS = extensions_for(
    FileCategory.OFFICE_DOC,
    FileCategory.PRESENTATION,
    FileCategory.EMAIL,
    FileCategory.EBOOK,
)
_IMAGE_EXTENSIONS = extensions_for(FileCategory.IMAGE)
_AUDIO_EXTENSIONS = extensions_for(FileCategory.AUDIO)
_VIDEO_EXTENSIONS = extensions_for(FileCategory.VIDEO)
_ARCHIVE_EXTENSIONS = extensions_for(FileCategory.ARCHIVE)
_SIGNATURE_EXTENSIONS = extensions_for(FileCategory.SIGNATURE)

_TRANSCRIPTION_COMPANY_ID_REQUIRED = (
    "Транскрипция audio/video требует ReadOptions.transcription_company_id "
    + "или активной компании в контексте платформы."
)


def _normalize_extension(file_name: str) -> str:
    return Path(file_name).suffix.lower()


def guess_mime(file_name: str) -> str | None:
    mime, _ = mimetypes.guess_type(file_name)
    return mime


def _payload_to_text(payload: bytes | str | EmailMessage | None) -> str:
    if isinstance(payload, bytes):
        return payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        return payload
    return ""


def _text_or_none(value: str | datetime | None) -> str | None:
    if value is None:
        return None
    text = value.strip() if isinstance(value, str) else str(value).strip()
    return text if text else None


def _sniff_pdf(raw: bytes) -> bool:
    return len(raw) >= 5 and raw[:5] == b"%PDF-"


_OLE_COMPOUND_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _is_msword_ole_compound(raw: bytes) -> bool:
    """Бинарный Word 97–2003 (Compound File), ожидаемый antiword."""
    return (
        len(raw) >= len(_OLE_COMPOUND_MAGIC)
        and raw[: len(_OLE_COMPOUND_MAGIC)] == _OLE_COMPOUND_MAGIC
    )


def _is_zip_local_header_magic(raw: bytes) -> bool:
    """ZIP local file header (DOCX/XLSX и др. — OOXML под неверным расширением .doc)."""
    return len(raw) >= 4 and raw[:4] == b"PK\x03\x04"


def _pptx_picture_asset(shape: _PptxShape, *, include_bytes: bool) -> ReadAsset | None:
    if shape.shape_type != pptx_enum_shapes.MSO_SHAPE_TYPE.PICTURE:
        return None
    image = shape.image
    content_type = image.content_type
    if not content_type.strip():
        raise FileReadError("PPTX picture has no content_type")
    return ReadAsset.from_bytes(
        image.blob,
        content_type=content_type,
        kind=ReadAssetKind.EMBEDDED_IMAGE,
        include_bytes=include_bytes,
    )


def _try_antiword(raw: bytes) -> str | None:
    """Запускает antiword; возвращает текст или None при сбое."""
    antiword = shutil.which("antiword")
    if antiword is None:
        return None
    with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as doc_file:
        _ = doc_file.write(raw)
        doc_path = doc_file.name
    try:
        proc = subprocess.run([antiword, doc_path], capture_output=True, timeout=60)
    finally:
        Path(doc_path).unlink(missing_ok=True)
    if proc.returncode != 0:
        return None
    text = proc.stdout.decode("utf-8", errors="replace").strip()
    return text or None


def _extract_text_from_ole_word_stream(raw: bytes) -> str | None:
    """
    Fallback извлечения текста из WordDocument stream OLE compound .doc.

    Не парсит структуру FIB полноценно (это сотни страниц спецификации MS-DOC),
    а вытаскивает читаемые ASCII/UTF-16 строки длиной >= 4 символов.
    Используется когда antiword не справляется (формат Word 95 / минимальные .doc).
    """
    typed_olefile = module_sdk(olefile, _OleFileModule)

    if not typed_olefile.isOleFile(BytesIO(raw)):
        return None
    try:
        ole = typed_olefile.OleFileIO(BytesIO(raw))
    except Exception:
        return None
    try:
        if not ole.exists("WordDocument"):
            return None
        stream = ole.openstream("WordDocument").read()
    finally:
        ole.close()
    chunks: list[str] = []
    # ASCII-строки длиной >= 4 печатаемых символов
    for match in re.finditer(rb"[\x20-\x7e\r\n\t]{4,}", stream):
        chunks.append(match.group().decode("ascii", errors="replace"))
    chunks.extend(_utf16_le_readable_chunks(stream))
    text = "\n".join(chunks).strip()
    return text or None


def _utf16_le_readable_chunks(stream: bytes) -> list[str]:
    """Читаемые куски WordDocument stream как UTF-16 LE. Битый хвост байт отбрасывается."""
    decoded16 = stream.decode("utf-16-le", errors="ignore")
    return [
        match.group()
        for match in re.finditer(r"[\u0020-\u00ff\u0400-\u04ff\u0100-\u017f]{4,}", decoded16)
    ]


def _kind_from_extension(ext: str) -> FileReadKind:
    if ext in _ARCHIVE_EXTENSIONS:
        return FileReadKind.ARCHIVE
    if ext == ".pdf":
        return FileReadKind.PDF
    if ext in (".html", ".htm"):
        return FileReadKind.HTML
    if ext in _TEXT_EXTENSIONS:
        return FileReadKind.TEXT
    if ext in _DATA_TABLE_EXTENSIONS:
        return FileReadKind.DATA_TABLE
    if ext in _SPREADSHEET_EXTENSIONS:
        return FileReadKind.SPREADSHEET
    if ext in _OFFICE_EXTENSIONS or ext in _SIGNATURE_EXTENSIONS:
        return FileReadKind.OFFICE
    if ext in _IMAGE_EXTENSIONS:
        return FileReadKind.IMAGE
    if ext in _AUDIO_EXTENSIONS:
        return FileReadKind.AUDIO
    if ext in _VIDEO_EXTENSIONS:
        return FileReadKind.VIDEO
    return FileReadKind.UNKNOWN


class FileDecoder:
    """Decodes source bytes, pages and assets for the extraction engine."""

    _process_files_service: ClassVar[FilesService | None] = None
    _process_text_transform: ClassVar[TextTransformService | None] = None

    @staticmethod
    def configure_asset_persist(files_service: FilesService) -> None:
        FileDecoder._process_files_service = files_service

    @classmethod
    def require_files_service(cls) -> FilesService:
        if cls._process_files_service is None:
            raise ValueError(
                "FileReader persist: files_service is not configured — "
                + "call FileReader.configure_asset_persist at process start"
            )
        return cls._process_files_service

    @staticmethod
    def configure_text_transform(text_transform: TextTransformService) -> None:
        FileDecoder._process_text_transform = text_transform

    @classmethod
    def require_text_transform(cls) -> TextTransformService:
        if cls._process_text_transform is None:
            raise ValueError(
                "FileReader text transform is not configured — "
                + "call FileReader.configure_text_transform at process start"
            )
        return cls._process_text_transform

    def recognize_file_type(self, *, file_name: str, head: bytes | None = None) -> FileTypeInfo:
        ext = _normalize_extension(file_name)
        mime = guess_mime(file_name)
        kind = _kind_from_extension(ext)
        if head is not None and _sniff_pdf(head):
            kind = FileReadKind.PDF
            mime = "application/pdf"
        if kind == FileReadKind.UNKNOWN and mime:
            if mime.startswith("image/"):
                kind = FileReadKind.IMAGE
            elif mime.startswith("audio/"):
                kind = FileReadKind.AUDIO
            elif mime.startswith("video/"):
                kind = FileReadKind.VIDEO
            elif mime == "application/pdf":
                kind = FileReadKind.PDF
            elif mime == "text/html":
                kind = FileReadKind.HTML
            elif mime in ("text/plain", "text/markdown", "text/csv"):
                kind = FileReadKind.TEXT
        return FileTypeInfo(detected_kind=kind, content_type=mime, extension=ext)

    async def resolve_source(
        self,
        source: SourceInput,
        file_name: str | None,
        opts: ReadOptions,
    ) -> tuple[bytes, str]:
        if isinstance(source, bytes):
            if not file_name or not str(file_name).strip():
                raise ValueError("file_name is required when source=bytes")
            return source, str(file_name)

        path = source if isinstance(source, Path) else Path(str(source).strip())
        if path.is_file():
            data = await _read_local_file_bytes(path)
            name = file_name if file_name else path.name
            return data, name

        s = str(source).strip()
        if s.startswith(("http://", "https://")):
            data = await _read_http_bytes(s)
            tail = s.rsplit("/", 1)[-1]
            guessed = tail.split("?")[0] if tail else "file"
            name = file_name if file_name else (guessed or "file")
            return data, name

        fid: str | None = None
        if isinstance(opts.source_file_id, str) and opts.source_file_id.strip():
            fid = opts.source_file_id.strip()
        if not fid:
            fid = file_id_from_download_url(s)
        if fid:
            data, default_name = await _read_stored_file_by_id(fid)
            name = file_name if file_name else default_name
            return data, name

        raise FileReadError(f"File not found: {s}")

    async def read_raw_bytes(
        self,
        raw: bytes,
        name: str,
        opts: ReadOptions,
    ) -> FileReadResult:
        source_checksum = compute_content_checksum_sha256(raw)
        info = self.recognize_file_type(file_name=name, head=raw[:8192])
        mime = info.content_type or guess_mime(name)

        if info.detected_kind == FileReadKind.IMAGE:
            result = await _read_image_impl(raw, name, mime or "application/octet-stream", opts)
        elif info.detected_kind in (FileReadKind.AUDIO, FileReadKind.VIDEO):
            result = await _read_media(raw, name, mime, info.detected_kind, opts)
        else:
            try:
                result = await asyncio.to_thread(_read_primary_sync, raw, name, mime, info, opts)
            except FileReadError as primary_error:
                if not _can_use_plain_text_handler_fallback(raw, name, info.detected_kind):
                    raise
                result = await asyncio.to_thread(
                    _read_plain_text_handler_fallback_sync,
                    raw,
                    name,
                    mime,
                    info,
                    opts,
                    primary_error,
                )

        result = result.model_copy(
            update={
                "source_file_id": opts.source_file_id,
                "source_checksum": source_checksum,
            }
        )
        if result.page_count != len(result.pages):
            raise RuntimeError("FileReadResult invariant: page_count must match len(pages)")
        return result

    async def raw_from_file_ref(
        self,
        file_ref: FileRef,
        opts: ReadOptions,
    ) -> tuple[bytes, str]:
        if file_ref.url is not None and file_ref.url.startswith(("http://", "https://")):
            return await self.resolve_source(file_ref.url, file_ref.original_name, opts)

        source: SourceInput = ""
        if file_ref.url is not None:
            source = file_ref.url

        return await self.resolve_source(source, file_ref.original_name, opts)


async def run_vision_on_image_bytes(
    raw: bytes,
    *,
    file_name: str,
    mime: str,
    prompt: str,
    vision_model: str | None = None,
    compression: CompressionMode = CompressionMode.NEVER,
    ocr: bool = False,
    trace_name: Literal[
        "core.files.reader.vision", "core.files.reader.page_vision"
    ] = "core.files.reader.vision",
) -> str:
    """Запускает vision LLM на переданных байтах изображения, возвращает извлечённый текст."""
    payload, payload_mime = await asyncio.to_thread(
        prepare_visual_payload, raw, file_name=file_name, mime=mime, compression=compression, ocr=ocr,
    )
    message = Message(
        message_id=str(uuid.uuid4()),
        role=Role.ROLE_USER,
        parts=[
            Part(text=prompt),
            Part(
                raw=payload,
                media_type=payload_mime,
                filename=file_name,
            ),
        ],
    )
    resolved_llm = resolve_vision_ai_model(vision_model)
    llm = FileDecoder.require_text_transform().llm_runtime.vision_client(resolved_llm)
    actx = get_context()
    if actx is None or actx.active_company is None:
        raise ValueError("Context with active_company is required for vision image reading")
    if not str(actx.user.user_id).strip():
        raise ValueError(
            "Context with user is required for vision image reading (billing and notifications)"
        )
    async with traced_operation(
        trace_name,
        event_type="llm.vision",
        operation_category="llm",
        extra_attributes={
            tattr.ATTR_FILES_FILE_NAME: file_name,
            tattr.ATTR_FILES_MIME: payload_mime,
            tattr.ATTR_FILES_BYTES: len(raw),
            tattr.ATTR_FILES_PAYLOAD_BYTES: len(payload),
            tattr.ATTR_LLM_MODEL: resolved_llm.model,
            tattr.ATTR_LLM_PROVIDER: resolved_llm.provider,
        },
    ) as span:
        vision_result = await llm.invoke(
            [message],
            json_output=False,
            extra_body={"reasoning_effort": "none"},
        )
        span.set_attribute(tattr.ATTR_FILES_CHARS, len(str(vision_result)))
    return str(vision_result)


async def _read_image_impl(
    raw: bytes,
    file_name: str,
    mime: str,
    opts: ReadOptions,
) -> FileReadResult:
    if not mime.strip():
        raise FileReadError(f"image has no content_type: {file_name}")
    asset = ReadAsset.from_bytes(
        raw,
        content_type=mime,
        kind=ReadAssetKind.EMBEDDED_IMAGE,
        include_bytes=opts.include_asset_bytes,
    )
    page = ReadPage(index=0, text="", assets=[asset], label=None)
    return FileReadResult(
        file_name=file_name,
        content_type=mime,
        detected_kind=FileReadKind.IMAGE,
        page_count=1,
        pages=[page],
        warnings=[],
    )


def _read_html_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """HTML: trafilatura для контентных страниц + BeautifulSoup fallback для простой/частичной разметки."""
    del opts
    html = _decode_text_bytes(raw, file_name)
    try:
        extracted = trafilatura.extract(
            html,
            output_format="txt",
            include_links=True,
            include_tables=True,
            include_images=False,
            favor_recall=True,
        )
    except Exception:
        extracted = None
    # Резерв на BeautifulSoup для простой/частичной HTML-разметки
    if extracted is None or extracted.strip() == "":
        soup = bs4.BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        extracted = soup.get_text(separator="\n", strip=True)
    if not extracted or not extracted.strip():
        raise FileReadError(f"HTML contains no text: {file_name}")
    page = ReadPage(index=0, text=extracted, assets=[], label=None)
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "text/html",
        detected_kind=FileReadKind.HTML,
        page_count=1,
        pages=[page],
        warnings=[],
    )


def _decode_text_bytes(raw: bytes, file_name: str) -> str:
    """Декодирует текстовый файл с учётом BOM и авто-детекции кодировки."""
    # Порядок проверки BOM важен: 4-байтовые UTF-32 перед 2-байтовыми UTF-16
    boms = [
        (b"\xff\xfe\x00\x00", "utf-32-le"),
        (b"\x00\x00\xfe\xff", "utf-32-be"),
        (b"\xff\xfe", "utf-16-le"),
        (b"\xfe\xff", "utf-16-be"),
        (b"\xef\xbb\xbf", "utf-8-sig"),
    ]
    for bom_bytes, codec in boms:
        if raw.startswith(bom_bytes):
            return raw.decode(codec)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        best = charset_normalizer.from_bytes(raw).best()
        if best is None:
            raise FileReadError(f"Failed to detect text file encoding: {file_name}")
        return str(best)


def _read_plain_text_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    del opts
    text = _decode_text_bytes(raw, file_name)
    page = ReadPage(index=0, text=text, assets=[], label=None)
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "text/plain",
        detected_kind=FileReadKind.TEXT,
        page_count=1,
        pages=[page],
        warnings=[],
    )


def _read_data_table_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    del opts
    text = summarize_sqlite_bytes(raw)
    page = ReadPage(index=0, text=text, assets=[], label="schema")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/vnd.sqlite3",
        detected_kind=FileReadKind.DATA_TABLE,
        page_count=1,
        pages=[page],
        warnings=[],
    )


def _read_xls_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    del opts
    book = xlrd.open_workbook(file_contents=raw)
    pages: list[ReadPage] = []
    for sheet_idx in range(book.nsheets):
        sheet = book.sheet_by_index(sheet_idx)
        rows: list[str] = []
        for row_idx in range(sheet.nrows):
            cells: list[str] = []
            for col_idx in range(sheet.ncols):
                cell = sheet.cell(row_idx, col_idx)
                value = cell.value
                if cell.ctype == xlrd.XL_CELL_EMPTY:
                    cells.append("")
                else:
                    cells.append(
                        str(value).rstrip("0").rstrip(".")
                        if isinstance(value, float) and value.is_integer()
                        else str(value)
                    )
            row_text = "\t".join(cells).rstrip()
            if row_text:
                rows.append(row_text)
        if rows:
            sheet_text = "\n".join(rows)
            pages.append(
                ReadPage(
                    index=sheet_idx,
                    text=sheet_text,
                    assets=[],
                    label=sheet.name,
                    blocks=[ExtractBlock(kind=ExtractBlockKind.TABLE, text=sheet_text)],
                )
            )
    if not pages:
        raise FileReadError(f"xlrd extracted no data: {file_name}")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/vnd.ms-excel",
        detected_kind=FileReadKind.SPREADSHEET,
        page_count=len(pages),
        pages=pages,
        warnings=[],
    )


def _read_doc_choosing_backend_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """
    .doc:
      ZIP-сигнатура  → OOXML под расширением .doc → обработка как .docx.
      OLE compound   → antiword; если он падает (часто на маленьких/legacy Word 95/97) → olefile-fallback.
      Иначе          → ошибка.
    """
    if _is_zip_local_header_magic(raw):
        eff_name = f"{file_name[:-4]}.docx" if file_name.lower().endswith(".doc") else file_name
        eff_mime = mime or "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return read_word(raw, eff_name, eff_mime, opts)
    if _is_msword_ole_compound(raw):
        return _read_doc_ole_sync(raw, file_name, mime, opts)
    raise FileReadError(f".doc file was not recognized (no OLE/ZIP signatures): {file_name}")


def _read_doc_ole_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """OLE compound .doc: antiword первым, затем olefile-fallback извлечения plain текста."""
    del opts
    text = _try_antiword(raw)
    if not text:
        text = _extract_text_from_ole_word_stream(raw)
    if not text or not text.strip():
        raise FileReadError(f".doc file contains no extractable text: {file_name}")
    page = ReadPage(index=0, text=text, assets=[], label=None)
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/msword",
        detected_kind=FileReadKind.OFFICE,
        page_count=1,
        pages=[page],
        warnings=[],
    )


_PDF_MIN_EMBEDDED_IMAGE_PIXELS: int = 32 * 32
_PDF_MIN_EMBEDDED_IMAGE_BYTES: int = 512
_PDF_MIN_USABLE_TEXT_CHARS: int = 40
_PDF_MIN_MERGE_TEXT_CHARS: int = 10


def _pdf_text_printable_ratio(stripped: str) -> float:
    printable_count = sum(1 for ch in stripped if ch.isprintable() or ch in "\n\r\t")
    return printable_count / len(stripped)


def page_text_usable(text: str) -> bool:
    """True если текстовый слой единицы layout достаточен; иначе нужен vision/OCR."""
    stripped = text.strip()
    if not stripped:
        return False
    if len(stripped) < _PDF_MIN_USABLE_TEXT_CHARS:
        return False
    return _pdf_text_printable_ratio(stripped) >= 0.85


def page_text_for_merge(text: str) -> str:
    """Текстовый слой для merge с vision: короткий, но чистый текст сохраняем."""
    stripped = text.strip()
    if not stripped:
        return ""
    if len(stripped) < _PDF_MIN_MERGE_TEXT_CHARS:
        return ""
    if _pdf_text_printable_ratio(stripped) < 0.85:
        return ""
    return stripped


def _pdf_page_text(page: PdfPage) -> str:
    return page.get_text()


def _pdf_mime_from_extracted(ext: str) -> str:
    ext_lower = ext.lower().lstrip(".")
    if ext_lower in ("jpg", "jpeg"):
        return "image/jpeg"
    if ext_lower == "png":
        return "image/png"
    if ext_lower == "webp":
        return "image/webp"
    if ext_lower == "gif":
        return "image/gif"
    if ext_lower == "bmp":
        return "image/bmp"
    if ext_lower == "tiff":
        return "image/tiff"
    return f"image/{ext_lower}"


def _pdf_page_embedded_image_assets(
    page: PdfPage,
    doc: PdfDocument,
    *,
    include_bytes: bool,
) -> list[ReadAsset]:
    assets: list[ReadAsset] = []
    for image in _pdf_page_embedded_images(page, doc):
        bytes_b64: str | None = None
        if include_bytes:
            bytes_b64 = base64.b64encode(image.data).decode("utf-8")
        assets.append(
            ReadAsset(
                kind=ReadAssetKind.EMBEDDED_IMAGE,
                content_type=image.content_type,
                checksum=image.checksum,
                width=image.width,
                height=image.height,
                bytes_b64=bytes_b64,
            )
        )
    return assets


@dataclass(frozen=True)
class PdfPageImage:
    data: bytes
    content_type: str
    checksum: str
    width: int
    height: int


def _pdf_page_embedded_images(page: PdfPage, doc: PdfDocument) -> list[PdfPageImage]:
    images: list[PdfPageImage] = []
    for image_info in page.get_images(full=True):
        xref = image_info[0]
        try:
            extracted = doc.extract_image(xref)
        except pymupdf_lowlevel.FzErrorBase as exc:
            raise FileReadError(
                f"Failed to extract embedded image from PDF xref={xref}: {exc}"
            ) from exc
        except (ValueError, RuntimeError, OSError) as exc:
            raise FileReadError(
                f"Failed to extract embedded image from PDF xref={xref}: {exc}"
            ) from exc
        image_bytes = extracted["image"]
        width = extracted["width"]
        height = extracted["height"]
        if width * height < _PDF_MIN_EMBEDDED_IMAGE_PIXELS:
            continue
        if len(image_bytes) < _PDF_MIN_EMBEDDED_IMAGE_BYTES:
            continue
        mime = _pdf_mime_from_extracted(extracted["ext"])
        checksum = compute_content_checksum_sha256(image_bytes)
        images.append(
            PdfPageImage(
                data=image_bytes,
                content_type=mime,
                checksum=checksum,
                width=width,
                height=height,
            )
        )
    return images


def _require_str_object_map(value: JsonValue, where: str) -> JsonObject:
    if not isinstance(value, dict):
        raise FileReadError(f"{where} must be a dict")
    return value


def _require_object_list(value: JsonValue | None, where: str) -> list[JsonValue]:
    if not isinstance(value, list):
        raise FileReadError(f"{where} must be a list")
    return value


_PDF_BOUNDS = TypeAdapter(tuple[float, float, float, float])


def _pdf_table_at(tables: list[PdfTable], span: JsonObject) -> int | None:
    if not tables:
        return None
    x0, y0, x1, y1 = _PDF_BOUNDS.validate_python(span["bbox"])
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    for index, table in enumerate(tables):
        left, top, right, bottom = table.bbox
        if left <= x <= right and top <= y <= bottom:
            return index
    return None


def _pdf_structure_blocks(page: PdfPage) -> list[ExtractBlock]:
    raw = _require_str_object_map(page.get_text("dict"), "PDF get_text('dict')")
    blocks_raw = _require_object_list(raw.get("blocks"), "PDF dict.blocks")
    drawings = page.get_drawings() if any(
        isinstance(block, dict) and block.get("type") == 0 for block in blocks_raw
    ) else []
    tables = [
        table for table in page.find_tables(paths=drawings).tables
        if table.col_count > 1 and table.row_count > 1
    ] if drawings else []
    emitted: set[int] = set()
    sized: list[tuple[float | None, str]] = []
    span_texts: list[str] = []
    span_sizes: list[float] = []

    def flush_text() -> None:
        if span_texts:
            avg = sum(span_sizes) / len(span_sizes) if span_sizes else 0.0
            sized.append((avg, " ".join(span_texts)))
            span_texts.clear()
            span_sizes.clear()

    for block_raw in blocks_raw:
        block = _require_str_object_map(block_raw, "PDF dict.blocks item")
        if block.get("type") != 0:
            continue
        lines_raw = _require_object_list(block.get("lines"), "PDF block.lines")
        for line_raw in lines_raw:
            line = _require_str_object_map(line_raw, "PDF line")
            spans_raw = _require_object_list(line.get("spans"), "PDF line.spans")
            for span_raw in spans_raw:
                span = _require_str_object_map(span_raw, "PDF span")
                text_raw = span.get("text")
                if not isinstance(text_raw, str) or not text_raw.strip():
                    continue
                table_index = _pdf_table_at(tables, span)
                if table_index is not None:
                    if table_index not in emitted:
                        flush_text()
                        sized.append((None, markdown_table(tables[table_index].extract())))
                        emitted.add(table_index)
                    continue
                span_texts.append(text_raw.strip())
                size_raw = span.get("size")
                if isinstance(size_raw, (int, float)) and not isinstance(size_raw, bool):
                    span_sizes.append(float(size_raw))
        flush_text()
    if not sized:
        return []
    sizes = [size for size, _ in sized if size is not None and size > 0]
    body_size = sorted(sizes)[len(sizes) // 2] if sizes else 0.0
    blocks: list[ExtractBlock] = []
    for avg_size, joined in sized:
        if avg_size is None:
            blocks.append(ExtractBlock(kind=ExtractBlockKind.TABLE, text=joined))
            continue
        is_heading = body_size > 0 and avg_size >= body_size * 1.2 and avg_size >= body_size + 0.5
        if is_heading:
            blocks.append(ExtractBlock(kind=ExtractBlockKind.HEADING, text=joined, level=1))
        else:
            blocks.append(ExtractBlock(kind=ExtractBlockKind.PARAGRAPH, text=joined))
    return blocks


def _pdf_image_to_read_asset(image: PdfPageImage, *, kind: ReadAssetKind) -> ReadAsset:
    return ReadAsset(
        kind=kind,
        content_type=image.content_type,
        checksum=image.checksum,
        width=image.width,
        height=image.height,
        bytes_b64=base64.b64encode(image.data).decode("utf-8"),
    )


def _pdf_page_raster_png(page: PdfPage, fitz_module: FitzModule) -> PdfPageImage:
    mat = fitz_module.Matrix(2, 2)
    pix = page.get_pixmap(matrix=mat)
    img_bytes = pix.tobytes("png")
    return PdfPageImage(
        data=img_bytes,
        content_type="image/png",
        checksum=compute_content_checksum_sha256(img_bytes),
        width=pix.width,
        height=pix.height,
    )


_PDF_ENCRYPTED_WARNING = "PDF зашифрован; текст недоступен без пароля"


def _pdf_is_locked(doc: PdfDocument) -> bool:
    if not doc.needs_pass:
        return False
    return doc.authenticate("") == 0


def _open_pdf(fitz: FitzModule, raw: bytes) -> PdfDocument:
    try:
        return fitz.open(stream=raw, filetype="pdf")
    except (RuntimeError, ValueError) as exc:
        raise FileReadError("Cannot open PDF: invalid or incomplete data") from exc


def pdf_page_count(raw: bytes) -> int:
    fitz = renderer()
    doc = _open_pdf(fitz, raw)
    try:
        return doc.page_count
    finally:
        doc.close()


def _attachment(name: str, data: bytes, *, include_bytes: bool) -> ReadAsset:
    # Never trust a path or a declared media type from the sender.
    label = Path(name.replace("\\", "/")).name
    if not label or label in (".", "..") or any(ord(c) < 32 for c in label):
        raise FileReadError("Invalid attachment name")
    asset = ReadAsset.from_bytes(
        data,
        content_type=guess_mime(label) or "application/octet-stream",
        kind=ReadAssetKind.ATTACHMENT,
        include_bytes=include_bytes,
    )
    asset.original_name = label
    return asset


def _pdf_attachments(doc: PdfDocument) -> Iterable[ReadAsset]:
    count = doc.embfile_count()
    limits = ArchiveBudget()
    limits.reserve(entries=count)
    for index in range(count):
        info = doc.embfile_info(index)
        size = info.get("size")
        name = info.get("ufilename") or info.get("filename") or info.get("name")
        if not isinstance(name, str) or not isinstance(size, int):
            raise FileReadError("Invalid PDF attachment metadata")
        limits.reserve(size=size)
        data = doc.embfile_get(index)
        if len(data) != size:
            raise FileReadError("Invalid PDF attachment size")
        yield _attachment(name, data, include_bytes=True)


def iter_pdf_read_pages(
    raw: bytes,
    file_name: str,
    *,
    page_indices: set[int] | None = None,
    force_raster: bool = False,
    allow_raster: bool = True,
    warnings: list[str],
) -> Iterable[ReadPage]:
    """Внутренний PDF-reader: по одной ReadPage, без накопления всех картинок документа."""
    del file_name
    fitz = renderer()
    doc = _open_pdf(fitz, raw)
    try:
        page_count = doc.page_count
        if _pdf_is_locked(doc):
            warnings.append(_PDF_ENCRYPTED_WARNING)
            for index in range(page_count):
                if page_indices is not None and index not in page_indices:
                    continue
                yield ReadPage(
                    index=index,
                    label=default_page_label(index),
                    text="",
                    assets=[],
                    blocks=[],
                )
            return
        for index in range(page_count):
            if page_indices is not None and index not in page_indices:
                continue
            page = doc[index]
            text = _pdf_page_text(page)
            images = _pdf_page_embedded_images(page, doc)
            assets = [
                _pdf_image_to_read_asset(image, kind=ReadAssetKind.EMBEDDED_IMAGE)
                for image in images
            ]
            if force_raster or (allow_raster and not page_text_usable(text) and not assets):
                raster = _pdf_page_raster_png(page, fitz)
                assets.append(_pdf_image_to_read_asset(raster, kind=ReadAssetKind.PAGE_RASTER))
            if index == 0 and not force_raster:
                assets.extend(_pdf_attachments(doc))
            yield ReadPage(
                index=index,
                label=default_page_label(index),
                text=text,
                assets=assets,
                blocks=_pdf_structure_blocks(page),
            )
    finally:
        doc.close()


def _read_pdf_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    fitz = renderer()

    warnings: list[str] = []
    doc = _open_pdf(fitz, raw)
    pages: list[ReadPage] = []
    encrypt_pdf_warning = False
    try:
        n = doc.page_count
        for i in range(n):
            skip_raster = False
            page: PdfPage | None = None
            try:
                page = doc[i]
                text = _pdf_page_text(page)
            except (ValueError, RuntimeError) as exc:
                msg = str(exc).lower()
                if "encrypt" in msg or "password" in msg:
                    if not encrypt_pdf_warning:
                        warnings.append(_PDF_ENCRYPTED_WARNING)
                        encrypt_pdf_warning = True
                    text = ""
                    skip_raster = True
                else:
                    raise
            assets: list[ReadAsset] = []
            if opts.include_asset_bytes and not skip_raster:
                if page is None:
                    raise FileReadError(f"Failed to get PDF page: {file_name}#{i + 1}")
                assets.extend(
                    _pdf_page_embedded_image_assets(
                        page,
                        doc,
                        include_bytes=True,
                    )
                )
                if not page_text_usable(text) and not assets:
                    mat = fitz.Matrix(2, 2)
                    pix = page.get_pixmap(matrix=mat)
                    img_bytes = pix.tobytes("png")
                    checksum = compute_content_checksum_sha256(img_bytes)
                    assets.append(
                        ReadAsset(
                            kind=ReadAssetKind.PAGE_RASTER,
                            content_type="image/png",
                            checksum=checksum,
                            width=pix.width,
                            height=pix.height,
                            bytes_b64=base64.b64encode(img_bytes).decode("utf-8"),
                        )
                    )
            pages.append(
                ReadPage(
                    index=i,
                    text=text,
                    assets=assets,
                    label=default_page_label(i),
                    blocks=_pdf_structure_blocks(page) if page is not None else [],
                )
            )
    finally:
        doc.close()
    if not pages:
        warnings.append("PDF не содержит страниц")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/pdf",
        detected_kind=FileReadKind.PDF,
        page_count=len(pages),
        pages=pages,
        warnings=warnings,
    )


def _extract_block_from_unstructured(category: str, text: str) -> ExtractBlock | None:
    if category in {"PageBreak", "Header", "Footer"}:
        return None
    if category == "Title":
        return ExtractBlock(kind=ExtractBlockKind.HEADING, text=text, level=1)
    if category == "ListItem":
        return ExtractBlock(kind=ExtractBlockKind.LIST, text=text)
    if category == "Table":
        return ExtractBlock(kind=ExtractBlockKind.TABLE, text=text)
    if category in {"CodeSnippet", "Formula"}:
        return ExtractBlock(kind=ExtractBlockKind.CODE, text=text)
    if category in {"Image", "FigureCaption"}:
        return ExtractBlock(kind=ExtractBlockKind.FIGURE, text=text)
    return ExtractBlock(kind=ExtractBlockKind.PARAGRAPH, text=text)


def _unstructured_page_number(md: _UnstructuredMetadata | None) -> int | None:
    if md is None:
        return None
    page_number = md.page_number
    if isinstance(page_number, int):
        return page_number
    if isinstance(page_number, float) and page_number.is_integer():
        return int(page_number)
    if isinstance(page_number, str) and page_number.strip():
        return int(page_number.strip())
    return None


def _unstructured_group_key(
    kind: FileReadKind,
    md: _UnstructuredMetadata | None,
) -> tuple[str, str | None, bool]:
    if kind == FileReadKind.SPREADSHEET and md is not None:
        page_name = md.page_name
        if isinstance(page_name, str) and page_name.strip():
            sheet_name = page_name.strip()
            return f"sheet:{sheet_name}", sheet_name, False
    page_number = _unstructured_page_number(md)
    if page_number is None:
        return "page:0", None, True
    pn = page_number - 1
    if pn < 0:
        pn = 0
    return f"page:{pn}", None, False


def _read_unstructured_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    kind: FileReadKind,
) -> FileReadResult:
    partition = typed_view(
        unstructured_auto.partition,
        type(unstructured_auto.partition),
        _UnstructuredPartition,
    )

    warnings: list[str] = []
    file_obj = BytesIO(raw)
    try:
        elements = partition(file=file_obj, metadata_filename=file_name, languages=["rus", "eng"])
    except Exception as exc:
        raise FileReadError(f"Failed to parse file with Unstructured: {file_name}") from exc
    by_group: dict[str, list[ExtractBlock]] = defaultdict(list)
    group_order: list[str] = []
    group_labels: dict[str, str | None] = {}
    no_page_meta = False
    for el in elements:
        t = str(el).strip()
        if not t:
            continue
        category = el.category
        if not category.strip():
            raise FileReadError(f"Unstructured element has no category: {file_name}")
        block = _extract_block_from_unstructured(category, t)
        if block is None:
            continue
        md = el.metadata
        group_key, group_label, missing_page = _unstructured_group_key(kind, md)
        if missing_page:
            no_page_meta = True
        if group_key not in by_group:
            group_order.append(group_key)
            group_labels[group_key] = group_label
        by_group[group_key].append(block)
    if Path(file_name).suffix.lower() == ".xlsx":
        # The parser omits blank worksheets. Number the remaining sheets by
        # the workbook index so overview, windows and source citations agree.
        labels = office_units(raw, ".xlsx")
        order = [f"sheet:{label}" for label in labels]
        if not by_group.keys() <= set(order):
            raise FileReadError("Cannot match extracted cells to workbook sheets")
        group_order = order
        group_labels.update(zip(order, labels, strict=True))
    if not group_order:
        raise FileReadError(f"Unstructured extracted no text: {file_name}")
    if no_page_meta and len(by_group) == 1:
        warnings.append("Парсер не вернул номера страниц; весь текст на одной логической странице")
    pages: list[ReadPage] = []
    for seq, group_key in enumerate(group_order):
        blocks = by_group[group_key]
        body = "\n\n".join(block.text for block in blocks if block.text.strip())
        stored_label = group_labels[group_key]
        if stored_label is not None:
            label = stored_label
        else:
            label = default_page_label(seq)
        pages.append(ReadPage(index=seq, text=body, assets=[], label=label, blocks=blocks))
    detected = kind
    if kind == FileReadKind.UNKNOWN:
        detected = FileReadKind.OFFICE
    return FileReadResult(
        file_name=file_name,
        content_type=mime,
        detected_kind=detected,
        page_count=len(pages),
        pages=pages,
        warnings=warnings,
    )


def _read_pptx_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """PowerPoint .pptx через python-pptx; одна страница на слайд."""
    presentation = typed_view(
        pptx.Presentation,
        type(pptx.Presentation),
        _PptxPresentationFactory,
    )
    try:
        prs = presentation(BytesIO(raw))
    except Exception as exc:
        raise FileReadError(f"Failed to open PPTX: {file_name}") from exc
    pages: list[ReadPage] = []
    for slide_idx, slide in enumerate(prs.slides):
        chunks: list[str] = []
        blocks: list[ExtractBlock] = []
        assets: list[ReadAsset] = []
        for shape in slide.shapes:
            picture_asset = _pptx_picture_asset(
                shape,
                include_bytes=opts.include_asset_bytes,
            )
            if picture_asset is not None:
                assets.append(picture_asset)
            if shape.has_text_frame:
                text_frame = shape.text_frame
                paragraph_parts: list[str] = []
                for paragraph in text_frame.paragraphs:
                    for run in paragraph.runs:
                        if run.text:
                            paragraph_parts.append(run.text)
                            chunks.append(run.text)
                paragraph_text = "\n".join(part for part in paragraph_parts if part)
                if paragraph_text:
                    blocks.append(
                        ExtractBlock(kind=ExtractBlockKind.PARAGRAPH, text=paragraph_text)
                    )
            if shape.has_table:
                table = shape.table
                rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
                chunks.extend("\t".join(row) for row in rows)
                if any(any(row) for row in rows):
                    blocks.append(ExtractBlock(kind=ExtractBlockKind.TABLE, text=markdown_table(rows)))
        body = "\n".join(c for c in chunks if c)
        pages.append(
            ReadPage(
                index=slide_idx,
                text=body,
                assets=assets,
                label=f"slide_{slide_idx + 1}",
                blocks=blocks,
            )
        )
    if not pages:
        raise FileReadError(f"PPTX contains no slides: {file_name}")
    return FileReadResult(
        file_name=file_name,
        content_type=mime
        or "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        detected_kind=FileReadKind.OFFICE,
        page_count=len(pages),
        pages=pages,
        warnings=[],
    )


def _read_ppt_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """PowerPoint legacy .ppt: ZIP-сигнатура → переименовать как .pptx, иначе сообщить."""
    if _is_zip_local_header_magic(raw):
        return _read_pptx_sync(
            raw,
            file_name[:-4] + ".pptx" if file_name.lower().endswith(".ppt") else file_name,
            mime,
            opts,
        )
    raise FileReadError(
        f"Legacy .ppt (PowerPoint 97-2003) is not supported without libreoffice: {file_name}. "
        + "Convert it to .pptx."
    )


def _read_rtf_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """RTF через striprtf (чисто Python, без зависимостей)."""
    del opts
    try:
        rtf_text = raw.decode("utf-8", errors="replace")
        text = striprtf.rtf_to_text(rtf_text, errors="ignore")
    except Exception as exc:
        raise FileReadError(f"Failed to parse RTF: {file_name}") from exc
    if not text.strip():
        raise FileReadError(f"RTF is empty: {file_name}")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/rtf",
        detected_kind=FileReadKind.OFFICE,
        page_count=1,
        pages=[ReadPage(index=0, text=text, assets=[], label=None)],
        warnings=[],
    )


_ODF_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_ODF_DRAW = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
_ODF_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def _odf_repeat(element: ElementTree.Element, attr: str) -> int:
    raw = element.get(attr, "1")
    if not raw.isdecimal() or len(raw) > 7 or not 1 <= int(raw) <= 1_048_576:
        raise FileReadError("Invalid OpenDocument repetition")
    return int(raw)


def _odf_text(unit: ElementTree.Element) -> str:
    parts: list[str] = []
    for element in unit.iter():
        if element.tag not in {_ODF_TEXT + "p", _ODF_TEXT + "h"}:
            continue
        parts.append("".join(element.itertext()))
    return "\n".join(parts)


def _odf_sheet(unit: ElementTree.Element) -> str:
    rows: list[list[str]] = []
    pending_rows = 0
    remaining = 8_000_000
    for row in unit.iter(_ODF_TABLE + "table-row"):
        cells: list[str] = []
        blanks = 0
        repeats = _odf_repeat(row, _ODF_TABLE + "number-rows-repeated")
        for cell in row:
            if cell.tag not in {_ODF_TABLE + "table-cell", _ODF_TABLE + "covered-table-cell"}:
                continue
            count = _odf_repeat(cell, _ODF_TABLE + "number-columns-repeated")
            value = _odf_text(cell) or cell.get("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}value", "")
            if not value:
                blanks += count
                continue
            remaining -= (len(value) * count + blanks + count) * repeats
            if remaining < 0 or len(cells) + blanks + count > 16_384:
                raise FileReadError("OpenDocument table exceeds limit")
            cells.extend([""] * blanks)
            cells.extend([value] * count)
            blanks = 0
        if not cells:
            pending_rows += repeats
            continue
        if (len(rows) + pending_rows + repeats) * len(cells) > 1_000_000:
            raise FileReadError("OpenDocument table exceeds limit")
        rows.extend(list[str]() for _ in range(pending_rows))
        rows.extend([cells] * repeats)
        pending_rows = 0
    if len(rows) * max(map(len, rows), default=0) > 1_000_000:
        raise FileReadError("OpenDocument table exceeds limit")
    return markdown_table(rows)


def _read_odf_sync(raw: bytes, name: str, mime: str | None, info: FileTypeInfo) -> FileReadResult:
    pages: list[ReadPage] = []
    sheet = info.detected_kind == FileReadKind.SPREADSHEET
    units = opendocument_units(raw, info.extension)
    spaces = 0
    for index, unit in enumerate(units):
        for element in unit.iter():
            if element.tag == _ODF_TEXT + "s":
                count = _odf_repeat(element, _ODF_TEXT + "c")
                spaces += count
                if spaces > 1_000_000:
                    raise FileReadError("OpenDocument whitespace exceeds limit")
                element.text = " " * count
            elif element.tag == _ODF_TEXT + "tab":
                element.text = "\t"
            elif element.tag == _ODF_TEXT + "line-break":
                element.text = "\n"
        label = unit.get((_ODF_TABLE if sheet else _ODF_DRAW) + "name")
        body = _odf_sheet(unit) if sheet else _odf_text(unit)
        pages.append(ReadPage(index=index, label=label, text=body))
    if info.extension == ".odt" and not pages[0].text.strip():
        raise FileReadError(f"ODT is empty: {name}")
    return FileReadResult(
        file_name=name,
        content_type=mime,
        detected_kind=info.detected_kind,
        page_count=len(pages),
        pages=pages,
        layout_kind=None if info.extension == ".odt" else PageLayoutKind.NATIVE,
    )


def _read_signature_sync(
    raw: bytes, name: str, mime: str | None, opts: ReadOptions
) -> FileReadResult:
    """Expose the included certificates without asserting trust or signing identity."""
    warning = "Подлинность подписи и доверие к сертификатам не проверены."
    if raw.lower().startswith((b"mime-version:", b"content-type:")):
        message = _read_eml_sync(raw, name, mime, opts)
        message.warnings.append(warning)
        return message
    try:
        certificates = (
            pkcs7.load_pem_pkcs7_certificates(raw)
            if raw.startswith(b"-----BEGIN PKCS7")
            else pkcs7.load_der_pkcs7_certificates(raw)
        )
    except ValueError as exc:
        raise FileReadError("Invalid or unsupported signature container") from exc
    subjects = [cert.subject.rfc4514_string() for cert in certificates]
    body = "\n".join(["PKCS#7", warning, *(f"- {subject}" for subject in subjects)])
    return FileReadResult(
        file_name=name,
        content_type=mime,
        detected_kind=FileReadKind.OFFICE,
        page_count=1,
        pages=[ReadPage(index=0, text=body)],
        warnings=[warning],
    )


def _read_epub_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """EPUB через EbookLib + BeautifulSoup; одна страница на главу."""
    del opts
    typed_ebooklib = module_sdk(ebooklib, _EbooklibModule)
    typed_epub = module_sdk(epub, _EpubModule)

    # ebooklib читает только с диска, поэтому пишем во временный файл
    with tempfile.NamedTemporaryFile(suffix=".epub", delete=False) as epub_file:
        _ = epub_file.write(raw)
        epub_path = epub_file.name
    try:
        try:
            book = typed_epub.read_epub(epub_path)
        except Exception as exc:
            raise FileReadError(f"Failed to open EPUB: {file_name}") from exc
        pages: list[ReadPage] = []
        for idx, item in enumerate(book.get_items_of_type(typed_ebooklib.ITEM_DOCUMENT)):
            soup = bs4.BeautifulSoup(item.get_content(), "html.parser")
            text = soup.get_text(separator="\n", strip=True)
            if text:
                pages.append(
                    ReadPage(
                        index=len(pages),
                        text=text,
                        assets=[],
                        label=f"chapter_{idx + 1}",
                    )
                )
    finally:
        Path(epub_path).unlink(missing_ok=True)
    if not pages:
        raise FileReadError(f"EPUB contains no documents: {file_name}")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/epub+zip",
        detected_kind=FileReadKind.OFFICE,
        page_count=len(pages),
        pages=pages,
        warnings=[],
    )


def _read_msg_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """Outlook .msg через extract-msg (чисто Python)."""
    del opts
    typed_extract_msg = module_sdk(extract_msg, _ExtractMsgModule)

    with tempfile.NamedTemporaryFile(suffix=".msg", delete=False) as msg_file:
        _ = msg_file.write(raw)
        msg_path = msg_file.name
    try:
        try:
            msg = typed_extract_msg.openMsg(msg_path)
        except Exception as exc:
            raise FileReadError(f"Failed to open MSG: {file_name}") from exc
        try:
            parts: list[str] = []
            subject = _text_or_none(msg.subject)
            sender = _text_or_none(msg.sender)
            to = _text_or_none(msg.to)
            cc = _text_or_none(msg.cc)
            date = _text_or_none(msg.date)
            body = _text_or_none(msg.body)
            if subject:
                parts.append(f"Subject: {subject}")
            if sender:
                parts.append(f"From: {sender}")
            if to:
                parts.append(f"To: {to}")
            if cc:
                parts.append(f"Cc: {cc}")
            if date:
                parts.append(f"Date: {date}")
            if body:
                parts.append("")
                parts.append(body)
            text = "\n".join(parts)
        finally:
            msg.close()
    finally:
        Path(msg_path).unlink(missing_ok=True)
    if not text.strip():
        raise FileReadError(f"MSG is empty: {file_name}")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "application/vnd.ms-outlook",
        detected_kind=FileReadKind.OFFICE,
        page_count=1,
        pages=[ReadPage(index=0, text=text, assets=[], label=None)],
        warnings=[],
    )


def _read_eml_sync(
    raw: bytes,
    file_name: str,
    mime: str | None,
    opts: ReadOptions,
) -> FileReadResult:
    """RFC 822 .eml через встроенный stdlib email модуль."""
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
    except Exception as exc:
        raise FileReadError(f"Failed to parse EML: {file_name}") from exc
    parts: list[str] = []
    for header in ("Subject", "From", "To", "Cc", "Date"):
        v = msg.get(header)
        if v:
            parts.append(f"{header}: {v}")
    parts.append("")
    selected = msg.get_body(preferencelist=("plain", "html"))
    body = ""
    if selected is not None:
        try:
            body = _payload_to_text(_email_get_content(selected))
        except LookupError, UnicodeDecodeError:
            body = _payload_to_text(selected.get_payload(decode=True))
        if selected.get_content_type() == "text/html":
            body = bs4.BeautifulSoup(body, "html.parser").get_text(separator="\n", strip=True)
    assets: list[ReadAsset] = []
    limits = ArchiveBudget()
    pending: list[MIMEPart] = [msg]
    while pending:
        part = pending.pop()
        if part is selected:
            continue
        if part.get_content_type() == "message/rfc822":
            for message in part.iter_parts():
                payload = message.as_bytes()
                limits.reserve(entries=1, size=len(payload))
                assets.append(_attachment(part.get_filename() or "message.eml", payload, include_bytes=opts.include_asset_bytes))
        elif part.is_multipart():
            pending.extend(reversed(list(part.iter_parts())))
        elif (
            part.get_filename() or part.is_attachment() or part.get_content_disposition() == "inline"
            or part.get("Content-ID")
        ):
            decoded = part.get_payload(decode=True)
            if not isinstance(decoded, bytes):
                raise FileReadError("Invalid EML attachment")
            limits.reserve(entries=1, size=len(decoded))
            extension = mimetypes.guess_extension(part.get_content_type()) or ".bin"
            filename = part.get_filename() or f"attachment-{len(assets)+1}{extension}"
            attachment = _attachment(filename, decoded, include_bytes=opts.include_asset_bytes)
            content_id = str(part.get("Content-ID", "")).strip().removeprefix("<").removesuffix(">")
            if content_id and len(content_id) <= 998 and content_id.isprintable():
                attachment.content_id = content_id
            assets.append(attachment)
    if body:
        parts.append(body)
    text = "\n".join(parts)
    if not text.strip() and not assets:
        raise FileReadError(f"EML is empty: {file_name}")
    return FileReadResult(
        file_name=file_name,
        content_type=mime or "message/rfc822",
        detected_kind=FileReadKind.OFFICE,
        page_count=1,
        pages=[ReadPage(index=0, text=text, assets=assets, label=None)],
        warnings=[],
    )


_PLAIN_TEXT_HANDLER_FALLBACK_KINDS: frozenset[FileReadKind] = frozenset(
    {
        FileReadKind.OFFICE,
        FileReadKind.SPREADSHEET,
        FileReadKind.HTML,
        FileReadKind.UNKNOWN,
    }
)


def _decoded_text_usable_as_plain_text(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    printable_count = sum(1 for ch in stripped if ch.isprintable() or ch in "\n\r\t")
    return printable_count / len(stripped) >= 0.85


def _can_use_plain_text_handler_fallback(
    raw: bytes,
    file_name: str,
    kind: FileReadKind,
) -> bool:
    if _normalize_extension(file_name) in _SIGNATURE_EXTENSIONS or raw.startswith(b"PK\x03\x04"):
        return False
    if kind == FileReadKind.UNKNOWN and not _normalize_extension(file_name):
        return False
    if kind in (
        FileReadKind.PDF,
        FileReadKind.IMAGE,
        FileReadKind.AUDIO,
        FileReadKind.VIDEO,
        FileReadKind.TEXT,
    ):
        return False
    if _sniff_pdf(raw):
        return False
    if not raw:
        return False
    if kind not in _PLAIN_TEXT_HANDLER_FALLBACK_KINDS:
        return False
    try:
        text = _decode_text_bytes(raw, file_name)
    except FileReadError:
        return False
    return _decoded_text_usable_as_plain_text(text)


def _read_primary_sync(
    raw: bytes,
    name: str,
    mime: str | None,
    info: FileTypeInfo,
    opts: ReadOptions,
) -> FileReadResult:
    if info.detected_kind == FileReadKind.PDF or _sniff_pdf(raw):
        return _read_pdf_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.HTML:
        return _read_html_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.TEXT:
        return _read_plain_text_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.DATA_TABLE:
        return _read_data_table_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.SPREADSHEET and info.extension == ".xls":
        return _read_xls_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".docx":
        return read_word(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".doc":
        return _read_doc_choosing_backend_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".pptx":
        return _read_pptx_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".ppt":
        return _read_ppt_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".rtf":
        return _read_rtf_sync(raw, name, mime, opts)
    if info.extension in {".odt", ".odp", ".ods"}:
        return _read_odf_sync(raw, name, mime, info)
    if info.extension in _SIGNATURE_EXTENSIONS:
        return _read_signature_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".epub":
        return _read_epub_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".msg":
        return _read_msg_sync(raw, name, mime, opts)
    if info.detected_kind == FileReadKind.OFFICE and info.extension == ".eml":
        return _read_eml_sync(raw, name, mime, opts)
    if info.detected_kind in (FileReadKind.OFFICE, FileReadKind.SPREADSHEET):
        return _read_unstructured_sync(raw, name, mime, info.detected_kind)
    if info.detected_kind == FileReadKind.UNKNOWN:
        if not info.extension:
            raise FileReadError(f"File without an extension is not supported: {name}")
        return _read_unstructured_sync(raw, name, mime, FileReadKind.UNKNOWN)
    raise FileReadError(f"Unsupported type: {info.detected_kind}")


def _read_plain_text_handler_fallback_sync(
    raw: bytes,
    name: str,
    mime: str | None,
    info: FileTypeInfo,
    opts: ReadOptions,
    primary_error: FileReadError,
) -> FileReadResult:
    result = _read_plain_text_sync(raw, name, mime, opts)
    warning = (
        f"Содержимое прочитано как текст: обработчик {info.detected_kind.value} "
        f"не разобрал файл ({primary_error})."
    )
    warnings = list(result.warnings)
    warnings.append(warning)
    return result.model_copy(update={"warnings": warnings})


def _resolve_transcription_company_id(opts: ReadOptions) -> str:
    if opts.transcription_company_id is not None and opts.transcription_company_id.strip() != "":
        return opts.transcription_company_id.strip()
    ctx = get_context()
    if ctx is None or ctx.active_company is None:
        raise ValueError(_TRANSCRIPTION_COMPANY_ID_REQUIRED)
    company_id = ctx.active_company.company_id
    if company_id == "":
        raise ValueError(_TRANSCRIPTION_COMPANY_ID_REQUIRED)
    return company_id


async def media_layout(raw: bytes, file_name: str) -> tuple[PageLayout, MediaProbe]:
    probe = await probe_media(raw, Path(file_name).suffix)
    duration = probe.duration_ms
    segment = get_settings().media_transcriber.chunk_duration_seconds * 1000
    return PageLayout(
        kind=PageLayoutKind.NATIVE, unit="segment", page_size=0, duration_ms=duration,
        segment_ms=segment, pages_total=(duration + segment - 1) // segment,
    ), probe


def _timecode(ms: int) -> str:
    minutes, remainder = divmod(ms, 60000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02}.{millis:03}"


async def _read_media(
    raw: bytes, file_name: str, mime: str | None, kind: FileReadKind, opts: ReadOptions,
) -> FileReadResult:
    layout, probe = await media_layout(raw, file_name)
    assert layout.duration_ms and layout.segment_ms
    has_audio = any(stream.codec_type == "audio" for stream in probe.streams)
    video = any(stream.codec_type == "video" for stream in probe.streams) and kind == FileReadKind.VIDEO
    transcriber = MediaTranscriber(company_id=_resolve_transcription_company_id(opts)) if has_audio else None
    pages: list[ReadPage] = []
    warnings: list[str] = []
    stop = layout.count if opts.page_end < 0 else min(layout.count, opts.page_end + 1)
    with tempfile.TemporaryDirectory(prefix="media-window-") as directory:
        source = Path(directory) / "input"
        _ = await asyncio.to_thread(source.write_bytes, raw)
        for index in range(opts.page_start, stop):
            start = index * layout.segment_ms
            end = min(start + layout.segment_ms, layout.duration_ms)
            label = f"{_timecode(start)} – {_timecode(end)}"
            assets: list[ReadAsset] = []
            lines = [label]
            if transcriber:
                try:
                    audio = await asyncio.to_thread(audio_clip, source, start_ms=start, length_ms=end - start)
                except RuntimeError as exc:
                    raise FileReadError("Unable to extract the selected audio interval") from exc
                transcript = await transcriber.transcribe_audio(
                    audio_bytes=audio, file_name=f"{Path(file_name).stem}-{index}.mp3", content_type="audio/mpeg",
                )
                lines.append(f"Речь — {transcript.text}")
            else:
                lines.append("Аудиодорожки нет.")
            if video:
                if opts.sample_frames:
                    try:
                        frame = await asyncio.to_thread(video_frame, source, start)
                    except RuntimeError as exc:
                        raise FileReadError("Unable to extract the selected video frame") from exc
                    assets.append(ReadAsset.from_bytes(
                        frame, content_type="image/png", kind=ReadAssetKind.PAGE_RASTER,
                        include_bytes=opts.include_asset_bytes,
                    ))
                    lines.append("Кадр в начале интервала. Остальные кадры и титры не проверены.")
                else:
                    lines.append("Видеоряд и титры не проверены.")
            pages.append(ReadPage(index=index, text="\n\n".join(lines), assets=assets, label=label))
    if video:
        warnings.append("Покрытие видеоряда неполное. Таймкоды обозначают границы интервалов записи.")
    return FileReadResult(
        file_name=file_name, content_type=mime, detected_kind=kind,
        page_count=len(pages), pages=pages, warnings=warnings, media_layout=layout,
    )
