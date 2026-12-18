"""Vision-resilience: транскод неудобных форматов и сжатие растров перед multimodal LLM."""

from __future__ import annotations

from io import BytesIO
from math import isfinite
from pathlib import Path
from typing import Protocol
from xml.etree import ElementTree

import pillow_heif
from defusedxml import ElementTree as safe_xml
from defusedxml.common import DefusedXmlException
from PIL import Image, ImageOps
from PIL.GifImagePlugin import GifImageFile
from PIL.PngImagePlugin import PngImageFile
from PIL.WebPImagePlugin import WebPImageFile

from core.files.reader.exceptions import FileReadError
from core.files.reader.models import CompressionMode
from core.files.reader.mupdf import renderer
from core.imports import module_sdk


class _PillowHeifModule(Protocol):
    def register_heif_opener(self) -> None: ...


module_sdk(pillow_heif, _PillowHeifModule).register_heif_opener()

_TRANSCODE_EXTENSIONS: frozenset[str] = frozenset({".heic", ".heif", ".avif", ".svg"})
_TRANSCODE_MIME_TYPES: frozenset[str] = frozenset(
    {"image/heic", "image/heif", "image/avif", "image/svg+xml"}
)
_JPEG_MIME: str = "image/jpeg"
_COMPRESS_TARGET_BYTES: int = 4 * 1024 * 1024
_COMPRESS_MAX_DIMENSION: int = 2048
_COMPRESS_QUALITY: int = 82


def is_animated_image(image: Image.Image) -> bool:
    return isinstance(image, (GifImageFile, PngImageFile, WebPImageFile)) and image.is_animated


def _white_background(image: Image.Image) -> Image.Image:
    oriented = ImageOps.exif_transpose(image)
    if oriented.has_transparency_data:
        foreground = oriented.convert("RGBA")
        background = Image.new("RGB", foreground.size, "white")
        background.paste(foreground, mask=foreground.getchannel("A"))
        return background
    return oriented.convert("RGB")


def svg_png(raw: bytes) -> bytes:
    """Render a static vector without giving MuPDF external or active content."""
    try:
        root = safe_xml.fromstring(raw, forbid_dtd=True)
    except (ElementTree.ParseError, DefusedXmlException, RecursionError) as exc:
        raise FileReadError("Invalid or unsafe SVG") from exc
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        raise FileReadError("Invalid SVG root")
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()
        if tag in {"image", "script", "foreignobject", "style", "feimage", "use", "set"} or tag.startswith("animate"):
            raise FileReadError("SVG references and active content are not supported")
        for key, value in element.attrib.items():
            if key.rsplit("}", 1)[-1].lower().startswith(("href", "on")) or "url(" in value.lower():
                raise FileReadError("SVG references and active content are not supported")
    fitz = renderer()
    sanitized = BytesIO()
    try:
        ElementTree.ElementTree(root).write(sanitized, encoding="utf-8")
    except RecursionError as exc:
        raise FileReadError("SVG nesting limit exceeded") from exc
    document = fitz.open(stream=sanitized.getvalue(), filetype="svg")
    try:
        page = document[0]
        dimension = max(page.rect.width, page.rect.height)
        if not isfinite(dimension) or dimension <= 0:
            raise FileReadError("Invalid SVG size")
        scale = min(1.0, _COMPRESS_MAX_DIMENSION / dimension)
        return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=True).tobytes("png")
    finally:
        document.close()


def needs_transcode(*, file_name: str, mime: str) -> bool:
    ext = Path(file_name).suffix.lower()
    return ext in _TRANSCODE_EXTENSIONS or mime.lower() in _TRANSCODE_MIME_TYPES


def transcode_to_jpeg(raw: bytes, *, file_name: str, mime: str) -> tuple[bytes, str]:
    """HEIC/HEIF/AVIF/SVG → JPEG. Прочие форматы возвращаются без изменений."""
    ext = Path(file_name).suffix.lower()
    is_svg = ext == ".svg" or mime.lower() == "image/svg+xml"
    with Image.open(BytesIO(svg_png(raw) if is_svg else raw)) as image:
        rgb = _white_background(image)
    buffer = BytesIO()
    rgb.save(buffer, format="JPEG", quality=_COMPRESS_QUALITY)
    return buffer.getvalue(), _JPEG_MIME


def compress_image(raw: bytes) -> tuple[bytes, str]:
    """Сжимает растр в JPEG с ограничением размера стороны; уменьшает payload перед LLM."""
    with Image.open(BytesIO(raw)) as image:
        rgb = _white_background(image)
    width, height = rgb.size
    largest = max(width, height)
    if largest > _COMPRESS_MAX_DIMENSION:
        scale = _COMPRESS_MAX_DIMENSION / largest
        rgb = rgb.resize((max(int(width * scale), 1), max(int(height * scale), 1)))
    buffer = BytesIO()
    rgb.save(buffer, format="JPEG", quality=_COMPRESS_QUALITY)
    return buffer.getvalue(), _JPEG_MIME


def _focus_sparse_text(raw: bytes, mime: str) -> tuple[bytes, str]:
    """Enlarge sparse print for OCR without discarding any non-white pixel or altering the source."""
    with Image.open(BytesIO(raw)) as image:
        if image.width * image.height > _COMPRESS_MAX_DIMENSION**2 or is_animated_image(image):
            return raw, mime
        rgb = _white_background(image)
    bounds = ImageOps.invert(rgb).getbbox()
    if bounds is None:
        return raw, mime
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    if width * height * 4 >= rgb.width * rgb.height or max(width, height) >= _COMPRESS_MAX_DIMENSION // 2:
        return raw, mime
    margin = max(4, min(width, height))
    ink = ImageOps.expand(rgb.crop(bounds), border=margin, fill="white")
    scale = min(8, _COMPRESS_MAX_DIMENSION // max(ink.size))
    if scale < 2:
        return raw, mime
    output = BytesIO()
    ink.resize((ink.width * scale, ink.height * scale), Image.Resampling.LANCZOS).save(output, format="PNG")
    return output.getvalue(), "image/png"


def prepare_visual_payload(
    raw: bytes,
    *,
    file_name: str,
    mime: str,
    compression: CompressionMode,
    ocr: bool = False,
) -> tuple[bytes, str]:
    """Готовит байты картинки к отправке в LLM: транскод неудобных форматов + опциональное сжатие."""
    payload = raw
    payload_mime = mime
    if needs_transcode(file_name=file_name, mime=mime):
        payload, payload_mime = transcode_to_jpeg(payload, file_name=file_name, mime=mime)
    if ocr and payload_mime in ("image/png", "image/jpeg", "image/webp"):
        payload, payload_mime = _focus_sparse_text(payload, payload_mime)
    if compression == CompressionMode.BEFORE_LLM or (
        compression == CompressionMode.ON_ERROR and len(payload) > _COMPRESS_TARGET_BYTES
    ):
        payload, payload_mime = compress_image(payload)
    return payload, payload_mime
