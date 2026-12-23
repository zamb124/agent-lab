"""Vision resilience: транскод, compression, повторное чтение OCR."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from io import BytesIO

import pytest
from PIL import Image

from apps.flows.tools.files.files import read_file
from apps.frontend.di import FrontendDi
from core.files.reader.exceptions import FileReadError
from core.files.reader.models import CompressionMode, ReadFileEnvelope, ReadLane
from core.files.reader.vision import (
    compress_image,
    needs_transcode,
    prepare_visual_payload,
    transcode_to_jpeg,
)
from core.types import require_json_object
from tests.core.files.corpus.helpers import require_heic_entry_supported
from tests.core.files.corpus.manifest import CORPUS, POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.fixtures.file_reader import ReadCorpusFile
from tests.fixtures.s3 import require_s3_configured
from tests.fixtures.sandbox import BuiltinTool
from tests.flows.fixtures.state import workflow_state

_MINIMAL_SVG = b"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32">
  <rect width="32" height="32" fill="#336699"/>
</svg>
"""


def _make_avif_bytes() -> bytes:
    image = Image.new("RGB", (16, 16), color=(200, 40, 40))
    buffer = BytesIO()
    image.save(buffer, format="AVIF")
    return buffer.getvalue()


def test_needs_transcode_detects_heic_and_svg() -> None:
    assert needs_transcode(file_name="photo.heic", mime="image/heic") is True
    assert needs_transcode(file_name="icon.svg", mime="image/svg+xml") is True
    assert needs_transcode(file_name="photo.jpg", mime="image/jpeg") is False


def test_transcode_avif_to_jpeg() -> None:
    raw = _make_avif_bytes()
    payload, mime = transcode_to_jpeg(raw, file_name="sample.avif", mime="image/avif")
    assert mime == "image/jpeg"
    assert payload.startswith(b"\xff\xd8")


def test_transcode_svg_behavior() -> None:
    payload, mime = transcode_to_jpeg(_MINIMAL_SVG, file_name="icon.svg", mime="image/svg+xml")
    assert mime == "image/jpeg"
    assert payload.startswith(b"\xff\xd8")


@pytest.mark.parametrize(
    "destination", ["https://example.invalid/pixel.png", "file:///not-an-image"], ids=["https", "file"]
)
def test_svg_refuses_external_images(destination: str) -> None:
    svg = f'<svg xmlns="http://www.w3.org/2000/svg"><image href="{destination}"/></svg>'.encode()
    with pytest.raises(FileReadError, match="SVG references"):
        _ = transcode_to_jpeg(svg, file_name="external.svg", mime="image/svg+xml")


def test_sparse_text_focus_is_ocr_only_and_keeps_all_ink() -> None:
    original = Image.new("RGB", (1100, 500), "white")
    original.putpixel((10, 150), (230, 130, 130))
    original.putpixel((88, 160), (0, 0, 255))
    buffer = BytesIO()
    original.save(buffer, format="PNG")
    source = buffer.getvalue()
    raw, mime = prepare_visual_payload(
        source, file_name="stamp.png", mime="image/png", compression=CompressionMode.NEVER,
    )
    assert raw == source and mime == "image/png"
    focused, mime = prepare_visual_payload(
        source, file_name="stamp.png", mime="image/png", compression=CompressionMode.NEVER, ocr=True,
    )
    with Image.open(BytesIO(focused)) as result:
        assert mime == "image/png" and result.width < original.width
        assert result.getpixel((0, 0)) == (255, 255, 255)
        left, right = result.crop((0, 0, result.width // 2, result.height)), result.crop(
            (result.width // 2, 0, result.width, result.height),
        )
        green = left.getchannel("G").getextrema()[0]
        red = right.getchannel("R").getextrema()[0]
        assert isinstance(green, (int, float)) and green < 175
        assert isinstance(red, (int, float)) and red < 80


def test_ocr_does_not_trim_a_mark_in_the_corner() -> None:
    image = Image.new("RGB", (600, 420), "white")
    image.putpixel((0, 0), (255, 254, 255))
    image.putpixel((599, 419), (0, 0, 0))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    raw = buffer.getvalue()
    assert prepare_visual_payload(
        raw, file_name="page.png", mime="image/png", compression=CompressionMode.NEVER, ocr=True,
    ) == (raw, "image/png")


def test_compress_image_returns_jpeg() -> None:
    png_buffer = BytesIO()
    Image.new("RGB", (4096, 4096), color=(10, 20, 30)).save(png_buffer, format="PNG")
    payload, mime = compress_image(png_buffer.getvalue())
    assert mime == "image/jpeg"
    assert payload.startswith(b"\xff\xd8")
    assert len(payload) > 0


@pytest.mark.parametrize(
    "compression",
    [CompressionMode.NEVER, CompressionMode.BEFORE_LLM, CompressionMode.ON_ERROR],
)
def test_prepare_visual_payload_compression_modes(compression: CompressionMode) -> None:
    png_buffer = BytesIO()
    Image.new("RGB", (512, 512), color=(255, 0, 0)).save(png_buffer, format="PNG")
    raw = png_buffer.getvalue()
    payload, mime = prepare_visual_payload(
        raw,
        file_name="sample.png",
        mime="image/png",
        compression=compression,
    )
    assert mime in ("image/png", "image/jpeg")
    assert payload


@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_read_image_vision_heic_from_corpus(
    read_corpus_file: ReadCorpusFile,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    entry = next(entry for entry in CORPUS if entry.relative_path == "img/DA-1p.heic")
    require_heic_entry_supported(entry.relative_path)
    await mock_llm_redis([{"type": "text", "content": "MOCK_VISION"}] * 8)
    image = await read_corpus_file(entry, image_mode="ocr", compression="before_llm")
    assert image.read_lane == ReadLane.VISION
    assert not image.nested
    assert "MOCK_VISION" in image.results[0].result


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_read_image_vision_reuses_extracted_text(
    builtin_tool: BuiltinTool,
    frontend_di: FrontendDi,
    signed_tool_actor: str,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    require_s3_configured()
    entry = next(e for e in POSITIVE if e.relative_path == "img/example.jpg")
    ref = await store_corpus_in_files_service(frontend_di, entry)
    tool = builtin_tool(read_file.name)
    state = workflow_state(flow_id="vision_flow", user_id=signed_tool_actor, files=[ref])
    for reply in ("FIRST_OCR", "UNEXPECTED_SECOND_CALL"):
        await mock_llm_redis([{"type": "text", "content": reply}] * 8)
        payload = await tool.run({"names": [ref.original_name], "image_mode": "ocr", "compression": "never"}, state)
        result, = ReadFileEnvelope.model_validate(require_json_object(payload, "read_file.ocr")).files
        assert result.success, result.error
        assert "FIRST_OCR" in result.results[0].result
