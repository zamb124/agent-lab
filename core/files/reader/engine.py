"""Оркестратор read_file: resolve FileRef -> extract-cache -> render -> единый envelope.

Разделение: extract (дорого, кэшируется в Redis) vs render (дёшево, per-call срез страниц).
Первый read полностью извлекает файл в Universal Pages и кладёт в Redis; повторные read
— дешёвый render из кэша. Cache miss = перечитать из S3 и переположить, не падать.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path

from opentelemetry.trace import Span

from core.ai.router_flow import ProxyTurn
from core.config import get_settings
from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import FileRef, FileRefSource, file_id_from_download_url
from core.files.markdown import rewrite_image_paths
from core.files.models import FileRecord
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from core.files.reader.archive import (
    ArchiveBudget,
    entry_index,
    office_units,
    opendocument_units,
    read_archive,
)
from core.files.reader.asset_persist import persist_extract_asset
from core.files.reader.exceptions import FileReadError
from core.files.reader.extract_cache import (
    load_file_extract,
    load_vision_image,
    load_vision_page,
    store_file_extract,
    store_vision_image,
    store_vision_page,
)
from core.files.reader.markdown import (
    bind_nested_locations,
    file_uri,
    page_separator,
    render_markdown_page,
    strip_nested_bytes,
)
from core.files.reader.models import (
    DEFAULT_VIRTUAL_PAGE_SIZE,
    CompressionMode,
    ContentMode,
    Continuation,
    ExtractBlock,
    ExtractBlockKind,
    FileExtract,
    FileReadKind,
    FileResult,
    NestedContent,
    NestedMode,
    PageLayout,
    PageLayoutKind,
    PageResult,
    ReadAsset,
    ReadAssetKind,
    ReadCoverage,
    ReadFileArgs,
    ReadFileEnvelope,
    ReadLane,
    ReadOptions,
    ReadPage,
    RecognitionOptions,
    StopReason,
    UniversalPage,
    merge_file_ref_read_options,
    resolved_page_label,
)
from core.files.reader.nested import (
    nested_bytes,
    nested_from_page_assets,
    persist_nested_content,
)
from core.files.reader.render import render_file_result
from core.files.reader.service import (
    FileDecoder,
    SourceInput,
    guess_mime,
    is_file_ref_source,
    media_layout,
    page_text_for_merge,
    page_text_usable,
    pdf_page_count,
    read_pdf_pages,
    run_vision_on_image_bytes,
)
from core.files.reader.universal import (
    page_layout_kind_for_result,
    read_lane_for_kind,
    read_pages_for_layout,
)
from core.files.selection import FileSelection
from core.files.types import FileCategory, ext_to_category, ext_to_mime
from core.logging import get_logger
from core.models.file_page_text import FilePageText
from core.tracing import attributes as tattr
from core.tracing.operation_span import traced_operation

logger = get_logger(__name__)

# Верхний предел параллельных vision-вызовов на страницу: бережёт rate-limit провайдера,
# но убирает последовательное ожидание по числу картинок (page 3 menu_bar.pdf: 6 assets).
_PAGE_VISION_OCR_MAX_CONCURRENT = 4


def _file_ref_identity_for_source(
    source: SourceInput,
    *,
    raw: bytes,
    resolved_file_id: str | None,
) -> tuple[str | None, str | None]:
    if isinstance(resolved_file_id, str) and resolved_file_id.strip():
        return resolved_file_id.strip(), None

    if isinstance(source, Path):
        return None, source.resolve().as_uri()

    if isinstance(source, str):
        stripped = source.strip()
        if stripped.startswith(("http://", "https://")):
            return None, stripped
        parsed_file_id = file_id_from_download_url(stripped)
        if parsed_file_id is not None:
            return parsed_file_id, None
        path = Path(stripped)
        if path.is_file():
            return None, path.resolve().as_uri()

    checksum = compute_content_checksum_sha256(raw)
    return None, f"inline://sha256/{checksum}"


def read_options_from_args(
    args: ReadFileArgs,
    *,
    source_file_id: str | None = None,
    include_asset_bytes: bool = False,
) -> ReadOptions:
    return ReadOptions(
        page_start=args.page_start, page_end=args.page_end,
        sample_frames=args.image_mode != "refs" or args.forced_lane in (ReadLane.VISION, ReadLane.HYBRID),
        include_asset_bytes=include_asset_bytes,
        source_file_id=source_file_id,
        transcription_company_id=args.transcription_company_id,
    )


async def file_ref_from_source(
    reader: FileReader,
    source: SourceInput | FileRef,
    *,
    file_name: str | None = None,
    file_id: str | None = None,
) -> tuple[FileRef, bytes, str]:
    normalized_file_id = file_id.strip() if isinstance(file_id, str) and file_id.strip() else None
    async with traced_operation(
        "core.files.reader.resolve",
        operation_category="files",
        extra_attributes={
            tattr.ATTR_FILES_SOURCE: type(source).__name__,
            tattr.ATTR_FILES_FILE_NAME: file_name,
            tattr.ATTR_FILES_FILE_ID: normalized_file_id,
        },
    ) as span:
        return await _file_ref_from_source_inner(
            reader,
            source,
            file_name=file_name,
            normalized_file_id=normalized_file_id,
            span=span,
        )


async def _file_ref_from_source_inner(
    reader: FileReader,
    source: SourceInput | FileRef,
    *,
    file_name: str | None,
    normalized_file_id: str | None,
    span: Span,
) -> tuple[FileRef, bytes, str]:
    if isinstance(source, FileRef):
        file_ref = source
        if normalized_file_id is not None and file_ref.file_id is None:
            file_ref = file_ref.model_copy(update={"file_id": normalized_file_id})
        opts = ReadOptions(source_file_id=normalized_file_id or file_ref.file_id)
        opts = merge_file_ref_read_options(file_ref, opts)
        raw, resolved_name = await reader.raw_from_file_ref(file_ref, opts)
        display_name = (
            file_name.strip() if isinstance(file_name, str) and file_name.strip() else None
        ) or resolved_name
        span.set_attribute(tattr.ATTR_FILES_FILE_NAME, display_name)
        span.set_attribute(tattr.ATTR_FILES_BYTES, len(raw))
        return file_ref.model_copy(update={"original_name": display_name}), raw, display_name

    opts = ReadOptions(source_file_id=normalized_file_id)
    raw, resolved_name = await reader.resolve_source(source, file_name, opts)
    display_name = resolved_name
    resolved_id = normalized_file_id or opts.source_file_id
    file_type = reader.recognize_file_type(file_name=display_name, head=raw[:8192])
    content_type = file_type.content_type or guess_mime(display_name)
    if content_type is None or not content_type.strip():
        content_type = ext_to_mime(Path(display_name).suffix.lower())
    ref_file_id, ref_url = _file_ref_identity_for_source(
        source,
        raw=raw,
        resolved_file_id=resolved_id,
    )
    span.set_attribute(tattr.ATTR_FILES_FILE_NAME, display_name)
    span.set_attribute(tattr.ATTR_FILES_BYTES, len(raw))
    span.set_attribute(tattr.ATTR_FILES_FILE_TYPE, file_type.detected_kind.value)
    file_ref = FileRef(
        original_name=display_name,
        file_id=ref_file_id,
        url=ref_url,
        file_size=len(raw),
        content_type=content_type,
    )
    return file_ref, raw, display_name


def _file_id_of(file_ref: FileRef) -> str | None:
    if file_ref.file_id is not None and file_ref.file_id.strip():
        return file_ref.file_id.strip()
    if file_ref.url is not None:
        parsed = file_id_from_download_url(file_ref.url)
        if parsed:
            return parsed
    return None


def _display_name(file_ref: FileRef) -> str:
    return file_ref.original_name


def cached_extract_is_stale(extract: FileExtract) -> bool:
    """Пустой TEXT-кэш PDF до hybrid: страницы без текста и без vision."""
    if extract.kind in (FileReadKind.AUDIO, FileReadKind.VIDEO):
        return extract.page_layout.segment_ms != get_settings().media_transcriber.chunk_duration_seconds * 1000
    if extract.kind != FileReadKind.PDF:
        return False
    if extract.read_lane != ReadLane.TEXT:
        return False
    if not extract.pages:
        return True
    total_text = sum(len(page.text.strip()) for page in extract.pages)
    return total_text == 0


def _lazy_native_indices(pages_total: int, args: ReadFileArgs) -> tuple[set[int], bool]:
    """Окно native-страниц. lazy=True только если извлечено не всё (нельзя класть в полный кэш)."""
    start = args.page_start
    end = pages_total - 1 if args.page_end == -1 else min(args.page_end, pages_total - 1)
    target = set(range(start, end + 1))
    return target, len(target) != pages_total


def _merge_page_text(*, base_text: str, image_ocr_blocks: list[str]) -> str:
    parts: list[str] = []
    if base_text:
        parts.append(base_text)
    parts.extend(image_ocr_blocks)
    return "\n\n".join(parts)


def _require_asset_content_type(content_type: str | None) -> str:
    if content_type is None or not content_type.strip():
        raise FileReadError("asset has no content_type")
    return content_type


def _asset_extension(content_type: str) -> str:
    if content_type == "image/png":
        return "png"
    if content_type in {"image/jpeg", "image/jpg"}:
        return "jpg"
    if content_type == "image/webp":
        return "webp"
    if content_type == "image/gif":
        return "gif"
    raise FileReadError(f"unknown asset content_type: {content_type}")


def _asset_bytes(asset: ReadAsset, *, file_name: str, page_index: int) -> bytes:
    if not asset.bytes_b64:
        raise FileReadError(
            f"asset has no bytes at {file_name}#p{page_index + 1} ({asset.kind.value})"
        )
    return base64.b64decode(asset.bytes_b64)


async def _vision_ocr_image_bytes(
    image_bytes: bytes,
    *,
    file_name: str,
    mime: str,
    options: RecognitionOptions,
    file_id: str | None,
    checksum: str | None,
    page_index: int,
    image_checksum: str | None,
) -> str:
    prompt = _vision_prompt(options)
    if checksum is not None:
        checksum = compute_content_checksum_sha256(
            f"{checksum}:{options.image_mode}:{options.vision_model}:{options.compression}:{prompt}".encode()
        )
    async with traced_operation(
        "core.files.reader.vision_ocr",
        operation_category="files",
        extra_attributes={
            tattr.ATTR_FILES_FILE_NAME: file_name,
            tattr.ATTR_FILES_MIME: mime,
            tattr.ATTR_FILES_PAGE_INDEX: page_index,
            tattr.ATTR_FILES_FILE_ID: file_id,
            tattr.ATTR_FILES_BYTES: len(image_bytes),
        },
    ) as span:
        if image_checksum is not None:
            cached = await load_vision_image(
                file_id=file_id,
                checksum=checksum,
                page=page_index,
                image_checksum=image_checksum,
            )
            if cached is not None:
                span.set_attribute(tattr.ATTR_FILES_CACHE, "hit")
                return cached
        else:
            cached = await load_vision_page(file_id=file_id, checksum=checksum, page=page_index)
            if cached is not None:
                span.set_attribute(tattr.ATTR_FILES_CACHE, "hit")
                return cached

        span.set_attribute(tattr.ATTR_FILES_CACHE, "miss")
        vision_text = await run_vision_on_image_bytes(
            image_bytes,
            file_name=file_name,
            mime=mime,
            prompt=prompt,
            vision_model=options.vision_model,
            compression=options.compression,
            ocr=options.image_mode == "ocr",
        )
        if image_checksum is not None:
            await store_vision_image(
                file_id=file_id,
                checksum=checksum,
                page=page_index,
                image_checksum=image_checksum,
                text=vision_text,
            )
        else:
            await store_vision_page(
                file_id=file_id,
                checksum=checksum,
                page=page_index,
                text=vision_text,
            )
        return vision_text


async def _persist_page_assets(
    assets: list[ReadAsset],
    *,
    persist_namespace: str | None,
    source_file_id: str | None,
    file_name: str,
    page_index: int,
) -> list[FileRef]:
    if persist_namespace is None:
        return []
    if source_file_id is None or not source_file_id.strip():
        raise ValueError("index persist requires source file_id")
    if not assets:
        return []
    async with traced_operation(
        "core.files.reader.persist_assets",
        operation_category="files",
        extra_attributes={
            tattr.ATTR_FILES_FILE_NAME: file_name,
            tattr.ATTR_FILES_PAGE_INDEX: page_index,
            tattr.ATTR_FILES_ASSETS_COUNT: len(assets),
            tattr.ATTR_FILES_FILE_ID: source_file_id,
        },
    ):
        files_service = FileReader.require_files_service()
        refs: list[FileRef] = []
        for image_index, asset in enumerate(assets, start=1):
            if asset.kind == ReadAssetKind.ATTACHMENT:
                continue
            content_type = _require_asset_content_type(asset.content_type)
            ext = _asset_extension(content_type)
            original_name = f"{file_name}#p{page_index + 1}_img{image_index}.{ext}"
            refs.append(
                await persist_extract_asset(
                    files_service=files_service,
                    namespace_id=persist_namespace,
                    source_file_id=source_file_id.strip(),
                    original_name=original_name,
                    content_type=content_type,
                    data=_asset_bytes(asset, file_name=file_name, page_index=page_index),
                )
            )
        return refs


async def _materialize_read_page(
    page: ReadPage,
    *,
    kind: FileReadKind,
    file_name: str,
    options: RecognitionOptions,
    file_id: str | None,
    checksum: str | None,
    persist_namespace: str | None,
    force_vision: bool,
    forced_lane: ReadLane | None,
    include_nested: bool,
) -> tuple[UniversalPage, bool]:
    # The extract span already records page count, text size and lane. Only pages
    # with assets can trigger additional storage or recognition work.
    operation = traced_operation(
        "core.files.reader.page",
        operation_category="files",
        extra_attributes={
            tattr.ATTR_FILES_FILE_NAME: file_name,
            tattr.ATTR_FILES_PAGE_INDEX: page.index,
            tattr.ATTR_FILES_ASSETS_COUNT: len(page.assets),
            tattr.ATTR_FILES_LANE: (forced_lane.value if forced_lane is not None else None),
            tattr.ATTR_FILES_CHARS: len(page.text),
        },
    ) if page.assets else nullcontext()
    async with operation as span:
        materialized, vision_used = await _materialize_read_page_inner(
            page,
            kind=kind,
            file_name=file_name,
            options=options,
            file_id=file_id,
            checksum=checksum,
            persist_namespace=persist_namespace,
            force_vision=force_vision,
            forced_lane=forced_lane,
            include_nested=include_nested,
        )
        if span is not None:
            span.set_attribute(tattr.ATTR_FILES_LANE, materialized.content_mode.value)
        return materialized, vision_used


async def _materialize_read_page_inner(
    page: ReadPage,
    *,
    kind: FileReadKind,
    file_name: str,
    options: RecognitionOptions,
    file_id: str | None,
    checksum: str | None,
    persist_namespace: str | None,
    force_vision: bool,
    forced_lane: ReadLane | None,
    include_nested: bool,
) -> tuple[UniversalPage, bool]:
    text_usable = page_text_usable(page.text) if kind == FileReadKind.PDF else bool(page.text.strip())
    files = await _persist_page_assets(
        page.assets,
        persist_namespace=persist_namespace,
        source_file_id=file_id,
        file_name=file_name,
        page_index=page.index,
    )

    vision_used = False
    ocr_blocks: list[str] = []
    # Page-level hybrid: OCR assets when text unusable or forced vision/hybrid.
    # forced_lane=TEXT — только текст, без vision (даже если текст непригоден).
    images = [asset for asset in page.assets if asset.kind != ReadAssetKind.ATTACHMENT]
    need_vision = (
        forced_lane is not ReadLane.TEXT and bool(images) and (force_vision or kind == FileReadKind.VIDEO or not text_usable)
    )
    if need_vision:
        sem = asyncio.Semaphore(_PAGE_VISION_OCR_MAX_CONCURRENT)

        async def _ocr_image(image_index: int, asset: ReadAsset) -> str:
            async with sem:
                return await _vision_ocr_image_bytes(
                    _asset_bytes(asset, file_name=file_name, page_index=page.index),
                    file_name=f"{file_name}#p{page.index + 1}:img{image_index}",
                    mime=_require_asset_content_type(asset.content_type),
                    options=options,
                    file_id=file_id,
                    checksum=checksum,
                    page_index=page.index,
                    image_checksum=asset.checksum,
                )

        unique = {asset.checksum: asset for asset in images}
        results = await asyncio.gather(
            *(_ocr_image(index, asset) for index, asset in enumerate(unique.values(), start=1))
        )
        by_checksum = dict(zip(unique, results, strict=True))
        ocr_texts = [by_checksum[asset.checksum] for asset in images]
        vision_used = True
        ocr_blocks.extend(
            f"Текст кадра — {ocr_text}" if kind == FileReadKind.VIDEO else f"[image {image_index}]\n{ocr_text}"
            for image_index, ocr_text in enumerate(ocr_texts, start=1)
        )

    merge_text = (
        page_text_for_merge(page.text)
        if kind == FileReadKind.PDF and vision_used
        else page.text.strip()
    )
    merged = _merge_page_text(base_text=merge_text, image_ocr_blocks=ocr_blocks)
    text_blocks = list(page.blocks)
    if not text_blocks and merge_text:
        text_blocks = [ExtractBlock(kind=ExtractBlockKind.PARAGRAPH, text=merge_text)]
    if ocr_blocks:
        text_blocks.append(
            ExtractBlock(kind=ExtractBlockKind.PARAGRAPH, text="\n\n".join(ocr_blocks))
        )
    figure_blocks: list[ExtractBlock] = []
    if files:
        for file_ref in files:
            figure_blocks.append(
                ExtractBlock(kind=ExtractBlockKind.FIGURE, text="[figure]", files=[file_ref])
            )
    elif page.assets:
        for _asset in page.assets:
            figure_blocks.append(ExtractBlock(kind=ExtractBlockKind.FIGURE, text="[figure]"))
    addressed = {block.asset_index: block for block in text_blocks if block.asset_index is not None}
    for index, figure in enumerate(figure_blocks):
        if index in addressed:
            addressed[index].files = figure.files
        else:
            text_blocks.append(figure)
    blocks = text_blocks
    page_text = (
        merged
        if merged.strip()
        else "\n\n".join(
            block.text.strip() for block in blocks
            if block.kind != ExtractBlockKind.FIGURE and block.text.strip()
        )
    )
    if kind == FileReadKind.TEXT and not page.assets:
        page_text = page.text
    if kind == FileReadKind.IMAGE and vision_used:
        content_mode = ContentMode.VISION
    elif forced_lane is ReadLane.VISION and vision_used:
        content_mode = ContentMode.VISION
    elif vision_used:
        content_mode = ContentMode.HYBRID
    else:
        content_mode = ContentMode.FULL
    nested: list[NestedContent] = []
    if include_nested:
        nested = nested_from_page_assets(page, parent_name=file_name)
    return (
        UniversalPage(
            index=page.index,
            label=resolved_page_label(page.index, page.label),
            text=page_text,
            content_mode=content_mode,
            blocks=blocks,
            files=files,
            nested=nested,
        ),
        vision_used,
    )


def _strip_extract_for_cache(extract: FileExtract) -> FileExtract:
    pages = [
        page.model_copy(update={"nested": strip_nested_bytes(page.nested)})
        for page in extract.pages
    ]
    return extract.model_copy(update={"pages": pages})


async def _rehydrate_nested_from_raw(
    extract: FileExtract,
    *,
    raw: bytes,
    args: ReadFileArgs,
    resolved_name: str,
) -> FileExtract:
    """Восстанавливает bytes_b64 nested после cache hit."""
    if args.forced_lane is ReadLane.TEXT:
        return extract
    needs_bytes = any(item.bytes_b64 is None for page in extract.pages for item in page.nested)
    if not needs_bytes:
        return extract
    if extract.kind != FileReadKind.PDF:
        opts = read_options_from_args(
            args, source_file_id=extract.file_id, include_asset_bytes=True
        )
        reader = FileReader()
        result = await reader.read_raw_bytes(raw, resolved_name, opts)
        source_pages = read_pages_for_layout(result, file_name=extract.file_name)
        by_index = {page.index: page for page in source_pages}
        pages: list[UniversalPage] = []
        for page in extract.pages:
            source = by_index.get(page.index)
            if source is None:
                pages.append(page)
                continue
            nested = nested_from_page_assets(source, parent_name=extract.file_name)
            pages.append(page.model_copy(update={"nested": nested}))
        return extract.model_copy(update={"pages": pages})

    warnings: list[str] = []
    indices = {page.index for page in extract.pages}
    source_pages = await asyncio.to_thread(
        read_pdf_pages,
        raw,
        page_indices=indices,
        force_raster=False,
        warnings=warnings,
    )
    by_index = {page.index: page for page in source_pages}
    pages = []
    for page in extract.pages:
        source = by_index.get(page.index)
        if source is None:
            pages.append(page)
            continue
        nested = nested_from_page_assets(source, parent_name=extract.file_name)
        pages.append(page.model_copy(update={"nested": nested}))
    return extract.model_copy(update={"pages": pages})


async def _deliver_nested(
    extract: FileExtract,
    args: ReadFileArgs,
    *,
    limits: ArchiveBudget,
    parent: FileSelection | None,
) -> tuple[FileExtract, list[NestedContent], dict[str, str], set[str], list[str]]:
    """Persist/limit/compress nested; optional recursive OCR. Returns window nested for FileResult."""
    warnings: list[str] = list(extract.warnings)
    if args.forced_lane is ReadLane.TEXT:
        cleared = [page.model_copy(update={"nested": []}) for page in extract.pages]
        return extract.model_copy(update={"pages": cleared}), [], {}, set(), warnings

    start = args.page_start
    end = (
        extract.page_layout.count - 1
        if args.page_end == -1
        else min(args.page_end, extract.page_layout.count - 1)
    )
    window_nested: list[NestedContent] = []
    for page in extract.pages:
        if start <= page.index <= end:
            window_nested.extend(page.nested)

    omitted: set[str] = set()
    limited = window_nested
    if args.max_nested >= 0 and len(window_nested) > args.max_nested:
        limited = window_nested[: args.max_nested]
        for item in window_nested[args.max_nested :]:
            omitted.add(item.anchor)
        warnings.append(
            f"nested truncated to max_nested={args.max_nested} " + f"(had {len(window_nested)})"
        )

    # parts — bytes уходят в tool-result; page_summarizations — multimodal summarize
    # видит nested images даже при nested_mode=refs (после render refs strip'ит bytes).
    keep_bytes = args.nested_mode is NestedMode.PARTS or args.page_summarizations
    delivered: list[NestedContent] = []
    try:
        _ = FileReader.require_files_service()
        files_service_ready = True
    except ValueError:
        files_service_ready = False
    if extract.kind == FileReadKind.ARCHIVE:
        delivered = limited
    elif files_service_ready:
        for item in limited:
            if item.bytes_b64 is None or item.kind == ReadAssetKind.ATTACHMENT:
                delivered.append(item)
                continue
            delivered.append(
                await persist_nested_content(
                    item,
                    source_file_id=extract.file_id,
                    namespace_id=args.persist_assets_namespace,
                    keep_bytes=keep_bytes,
                )
            )
    else:
        delivered = limited
        if args.nested_mode is NestedMode.REFS and limited:
            warnings.append(
                "nested refs not persisted: FileReader.configure_asset_persist was not called"
            )

    if parent is not None:
        bind_nested_locations(delivered, parent)
    recursive_texts: dict[str, str] = {}
    read_lane = extract.read_lane
    descriptions: dict[str, str] = {}
    if args.max_depth and args.image_mode != "refs" and extract.kind != FileReadKind.IMAGE:
        for item in delivered:
            if (
                item.anchor in omitted
                or item.kind == ReadAssetKind.ATTACHMENT
                or any(
                    p.index == item.page_index
                    and p.content_mode in (ContentMode.HYBRID, ContentMode.VISION)
                    for p in extract.pages
                )
            ):
                continue
            if not item.content_type.startswith("image/"):
                continue
            if item.checksum and item.checksum in descriptions:
                recursive_texts[item.anchor] = descriptions[item.checksum]
                item.status = "expanded" if descriptions[item.checksum].strip() else "failed"
                continue
            raw = nested_bytes(item) if item.bytes_b64 else None
            if raw is None and item.file_id is not None:
                record = await FileRecord.get(item.file_id)
                if record is None:
                    raise FileReadError(f"nested file not found: {item.file_id}")
                handle = await FileGate().open_record(
                    record, SystemPrincipal(company_id=record.company_id or "")
                )
                raw = await handle.read_bytes()
            if raw is None:
                continue
            ocr = await _vision_ocr_image_bytes(
                raw,
                file_name=item.original_name,
                mime=item.content_type,
                options=args,
                file_id=extract.file_id,
                checksum=extract.source_checksum,
                page_index=item.page_index,
                image_checksum=item.checksum,
            )
            if item.checksum:
                descriptions[item.checksum] = ocr
            item.status = "expanded" if ocr.strip() else "failed"
            recursive_texts[item.anchor] = ocr
        if recursive_texts:
            read_lane = ReadLane.HYBRID

    if args.max_depth:
        for item in delivered:
            if item.kind != ReadAssetKind.ATTACHMENT or item.bytes_b64 is None:
                continue
            data = nested_bytes(item)
            if extract.kind != FileReadKind.ARCHIVE:
                limits.reserve(entries=1, size=len(data))
            reader = FileReader()
            info = reader.recognize_file_type(file_name=item.original_name, head=data[:8192])
            if info.detected_kind in (
                FileReadKind.AUDIO,
                FileReadKind.VIDEO,
                FileReadKind.UNKNOWN,
            ) or (info.detected_kind == FileReadKind.IMAGE and args.image_mode == "refs"):
                warnings.append(f"{item.anchor}: содержимое не извлечено, доступно по ссылке")
                continue
            child_args = args.model_copy(
                update={
                    "max_depth": args.max_depth - 1,
                    "page_start": 0,
                    "page_end": -1,
                    "page_offset": 0,
                    "persist_assets_namespace": None,
                }
            )
            try:
                if info.detected_kind == FileReadKind.ARCHIVE:
                    child_ref, _, _ = await file_ref_from_source(
                        reader, data, file_name=item.original_name
                    )
                    child = await _archive_extract(data, child_ref, child_args, limits)
                else:
                    child = await reader.read(data, child_args, file_name=item.original_name)
                child, descendants, texts, skipped, notes = await _deliver_nested(
                    child, child_args, limits=limits, parent=item.ref
                )
            except (FileReadError, ValueError) as exc:
                item.status = "failed"
                item.error = str(exc)
                warnings.append(f"{item.anchor}: {exc}")
                continue
            item.children = strip_nested_bytes(descendants)
            item.status = "expanded"
            warnings.extend(f"{item.anchor}: {note}" for note in notes)
            recursive_texts[item.anchor] = page_separator(child).join(
                render_markdown_page(
                    child, p, source=item.ref, recursive_texts=texts, omitted_anchors=skipped
                )
                for p in child.pages
            )
    delivered_by_anchor = {item.anchor: item for item in delivered}
    display: list[NestedContent] = []
    for item in window_nested:
        updated_item = delivered_by_anchor.get(item.anchor)
        display.append(
            updated_item
            if updated_item is not None
            else item.model_copy(update={"status": "omitted", "bytes_b64": None})
        )
    if parent is not None:
        bind_nested_locations(display, parent)

    by_page: dict[int, list[NestedContent]] = {}
    for item in display:
        by_page.setdefault(item.page_index, []).append(item)
    pages: list[UniversalPage] = []
    for page in extract.pages:
        page_nested = by_page.get(page.index)
        if page_nested is None:
            pages.append(page)
            continue
        pages.append(page.model_copy(update={"nested": page_nested}))
    updated = extract.model_copy(update={"pages": pages, "read_lane": read_lane})
    return updated, display, recursive_texts, omitted, warnings


async def _extract_document(
    file_ref: FileRef,
    args: ReadFileArgs,
    *,
    file_id: str | None,
    forced_lane: ReadLane | None,
    resolved_raw: bytes,
    resolved_name: str,
) -> FileExtract:
    async with traced_operation(
        "core.files.reader.extract",
        operation_category="files",
        extra_attributes={
            tattr.ATTR_FILES_FILE_NAME: _display_name(file_ref),
            tattr.ATTR_FILES_FILE_ID: file_id,
            tattr.ATTR_FILES_BYTES: len(resolved_raw),
            tattr.ATTR_FILES_LANE: forced_lane.value if forced_lane is not None else None,
        },
    ) as span:
        extract = await _extract_document_inner(
            file_ref,
            args,
            file_id=file_id,
            forced_lane=forced_lane,
            resolved_raw=resolved_raw,
            resolved_name=resolved_name,
        )
        span.set_attribute(tattr.ATTR_FILES_FILE_TYPE, extract.kind.value)
        span.set_attribute(tattr.ATTR_FILES_MIME, extract.mime_type)
        span.set_attribute(tattr.ATTR_FILES_PAGES_COUNT, len(extract.pages))
        span.set_attribute(tattr.ATTR_FILES_CHARS, extract.content_chars_total)
        span.set_attribute(tattr.ATTR_FILES_LANE, extract.read_lane.value)
        return extract


def _vision_prompt(args: RecognitionOptions) -> str:
    return args.vision_prompt.strip() or (
        "Извлеки дословно только видимый текст, сохрани структуру и отметь неразборчивое. "
        + "Сверь номера и идентификаторы посимвольно с оригиналом, сохрани регистр и разделители."
        if args.image_mode == "ocr"
        else "Опиши содержимое страницы и извлеки весь видимый текст."
    )


async def _extract_document_inner(
    file_ref: FileRef,
    args: ReadFileArgs,
    *,
    file_id: str | None,
    forced_lane: ReadLane | None,
    resolved_raw: bytes,
    resolved_name: str,
) -> FileExtract:
    file_name = _display_name(file_ref)
    reader = FileReader()
    info = reader.recognize_file_type(file_name=file_name, head=resolved_raw[:8192])
    if not args.allow_models and info.detected_kind in (FileReadKind.AUDIO, FileReadKind.VIDEO):
        raise FileReadError("Transcription requires allow_models=true")
    persist_namespace = args.persist_assets_namespace
    if persist_namespace is not None and (file_id is None or not file_id.strip()):
        raise ValueError("index persist requires source file_id")

    checksum = compute_content_checksum_sha256(resolved_raw)
    force_vision = forced_lane in (ReadLane.VISION, ReadLane.HYBRID)
    warnings: list[str] = []

    analyze = force_vision or (args.image_mode != "refs" and forced_lane != ReadLane.TEXT)
    if info.detected_kind == FileReadKind.PDF:
        pages_total = await asyncio.to_thread(pdf_page_count, resolved_raw)
        target_indices, lazy = _lazy_native_indices(pages_total, args)
        async with traced_operation(
            "core.files.reader.parse",
            operation_category="files",
            extra_attributes={
                tattr.ATTR_FILES_FILE_NAME: file_name,
                tattr.ATTR_FILES_FILE_TYPE: FileReadKind.PDF.value,
                tattr.ATTR_FILES_MIME: "application/pdf",
                tattr.ATTR_FILES_BYTES: len(resolved_raw),
                tattr.ATTR_FILES_PAGES_COUNT: pages_total,
            },
        ):
            source_pages = await asyncio.to_thread(
                read_pdf_pages,
                resolved_raw,
                page_indices=target_indices,
                force_raster=force_vision,
                allow_raster=analyze,
                warnings=warnings,
            )
        kind = FileReadKind.PDF
        mime_type = "application/pdf"
        page_layout = PageLayout(kind=PageLayoutKind.NATIVE, pages_total=pages_total, page_size=0)
    else:
        opts = read_options_from_args(args, source_file_id=file_id, include_asset_bytes=True)
        async with traced_operation(
            "core.files.reader.parse",
            operation_category="files",
            extra_attributes={
                tattr.ATTR_FILES_FILE_NAME: file_name,
                tattr.ATTR_FILES_FILE_TYPE: info.detected_kind.value,
                tattr.ATTR_FILES_BYTES: len(resolved_raw),
            },
        ) as parse_span:
            result = await reader.read_raw_bytes(resolved_raw, resolved_name, opts)
            parse_span.set_attribute(tattr.ATTR_FILES_FILE_TYPE, result.detected_kind.value)
            parse_span.set_attribute(
                tattr.ATTR_FILES_MIME, result.content_type or "application/octet-stream"
            )
        source_pages = read_pages_for_layout(result, file_name=file_name)
        kind = result.detected_kind
        mime_type = result.content_type or "application/octet-stream"
        layout_kind = page_layout_kind_for_result(result)
        if result.media_layout:
            page_layout = result.media_layout
        elif layout_kind is PageLayoutKind.NATIVE:
            page_layout = PageLayout(kind=layout_kind, pages_total=len(source_pages), page_size=0)
        else:
            page_layout = PageLayout(
                kind=layout_kind,
                pages_total=len(source_pages),
                page_size=DEFAULT_VIRTUAL_PAGE_SIZE,
            )
        warnings.extend(result.warnings)
        lazy = result.media_layout is not None and len(source_pages) != page_layout.count

    if kind == FileReadKind.SPREADSHEET:
        page_layout.unit = "sheet"
    elif kind == FileReadKind.IMAGE:
        page_layout.unit = "image"
    elif Path(file_name).suffix.lower() in {".pptx", ".ppt", ".odp"}:
        page_layout.unit = "slide"
    if force_vision and not any(page.assets for page in source_pages):
        if forced_lane is ReadLane.VISION:
            raise FileReadError(
                "lane=vision requires an image on the page, " + f"but type is {kind.value}"
            )
        warnings.append(f"hybrid: у {kind.value} нет ассетов на страницах, прочитан только текст")

    include_nested = forced_lane != ReadLane.TEXT and (
        kind != FileReadKind.IMAGE
        or forced_lane == ReadLane.VISION
        or args.nested_mode == NestedMode.PARTS
        or args.page_summarizations
    )
    universal: list[UniversalPage] = []
    any_vision_used = False
    for page in source_pages:
        materialized, vision_used = await _materialize_read_page(
            page,
            kind=kind,
            file_name=file_name,
            options=args,
            file_id=file_id,
            checksum=checksum,
            persist_namespace=persist_namespace,
            force_vision=force_vision,
            forced_lane=forced_lane if analyze else ReadLane.TEXT,
            include_nested=include_nested,
        )
        if vision_used:
            any_vision_used = True
        universal.append(materialized)

    if forced_lane is ReadLane.VISION:
        read_lane = ReadLane.VISION
    elif kind == FileReadKind.IMAGE:
        read_lane = ReadLane.VISION if any_vision_used else ReadLane.TEXT
    elif forced_lane is ReadLane.HYBRID or any_vision_used:
        read_lane = ReadLane.HYBRID
    else:
        read_lane = read_lane_for_kind(kind)

    content_chars_total = sum(len(page.text) for page in universal)

    extract = FileExtract(
        file_id=file_id,
        file_name=file_name,
        kind=kind,
        mime_type=mime_type,
        read_lane=read_lane,
        page_layout=page_layout,
        pages=universal,
        content_chars_total=content_chars_total,
        warnings=warnings,
        source_checksum=checksum,
    )
    if not lazy and _cacheable(args):
        await store_file_extract(_strip_extract_for_cache(extract))
    return extract


def _cacheable(args: ReadFileArgs) -> bool:
    return not (
        not args.allow_models
        or args.image_mode != "refs"
        or args.page_summarizations
        or args.nested_mode == NestedMode.PARTS
        or args.forced_lane
        or args.persist_assets_namespace
        or args.vision_prompt
        or args.vision_model
        or args.transcription_company_id
        or args.compression != CompressionMode.NEVER
    )


async def _get_or_extract(
    file_ref: FileRef,
    args: ReadFileArgs,
    *,
    forced_lane: ReadLane | None,
    resolved_raw: bytes,
    resolved_name: str,
) -> FileExtract:
    file_id = _file_id_of(file_ref)

    if ext_to_category(Path(resolved_name).suffix.lower()) == FileCategory.ARCHIVE:
        return await _archive_extract(resolved_raw, file_ref, args, ArchiveBudget())
    if forced_lane == ReadLane.TEXT:
        reader = FileReader()
        info = reader.recognize_file_type(file_name=_display_name(file_ref))
        if info.detected_kind in (FileReadKind.IMAGE, FileReadKind.AUDIO, FileReadKind.VIDEO):
            raise FileReadError(
                f"text lane is not applicable to type {info.detected_kind.value}; "
                + "use the universal read_file or a vision/stt tool"
            )

    async with traced_operation(
        "core.files.reader.extract_cache",
        operation_category="files",
        extra_attributes={
            tattr.ATTR_FILES_FILE_NAME: _display_name(file_ref),
            tattr.ATTR_FILES_FILE_ID: file_id,
        },
    ) as cache_span:
        digest = compute_content_checksum_sha256(resolved_raw)
        if file_ref.checksum and file_ref.checksum != digest:
            raise FileReadError("File version changed")
        cached = (
            await load_file_extract(file_id=file_id, checksum=digest) if _cacheable(args) else None
        )
        if cached is not None and not cached_extract_is_stale(cached):
            cache_span.set_attribute(tattr.ATTR_FILES_CACHE, "hit")
            return await _rehydrate_nested_from_raw(
                cached,
                raw=resolved_raw,
                args=args,
                resolved_name=resolved_name,
            )
        cache_span.set_attribute(tattr.ATTR_FILES_CACHE, "miss")

    return await _extract_document(
        file_ref,
        args,
        file_id=file_id,
        forced_lane=forced_lane,
        resolved_raw=resolved_raw,
        resolved_name=resolved_name,
    )


def failed_file_result(file_id: str | None, message: str, *, name: str = "") -> FileResult:
    return FileResult(
        file_name=name,
        file_id=file_id,
        success=False,
        error=message,
        coverage=ReadCoverage(failed=1),
        warnings=[],
        kind=FileReadKind.UNKNOWN,
        mime_type="application/octet-stream",
        read_lane=ReadLane.TEXT,
        page_layout=PageLayout(kind=PageLayoutKind.NATIVE, pages_total=0, page_size=0),
        pages_total=0,
        content_chars_total=0,
        page_start=0,
        pages_processed=0,
        complete=False,
        truncated=False,
        stop_reason=StopReason.ERROR,
        page_summarizations_used=False,
        results=[],
        continuation=Continuation(
            file_id=file_id, next_page_start=0, has_more=False, next_actions=[]
        ),
    )


async def _archive_extract(
    raw: bytes, ref: FileRef, args: ReadFileArgs, limits: ArchiveBudget,
    *, window_size: int | None = None,
) -> FileExtract:
    checksum = compute_content_checksum_sha256(raw)
    if ref.checksum and checksum != ref.checksum:
        raise FileReadError("File version changed")
    entries = await asyncio.to_thread(
        read_archive,
        raw,
        limits,
        name=ref.original_name,
        start=args.page_start,
        end=args.page_end,
        expand=args.max_nested if args.max_depth or args.nested_mode == NestedMode.PARTS else 0,
    )
    pages: list[UniversalPage] = []
    window = entries
    if window_size:
        end = args.page_start + window_size
        if args.page_end >= 0:
            end = min(args.page_end + 1, end)
        window = entries[args.page_start:end]
    for entry in window:
        anchor = f"entry-{entry.index}"
        text = f"{entry.name} · {entry.size} B"
        item = NestedContent(
            anchor=anchor,
            path=[anchor],
            status="failed" if entry.error else "ref",
            error=entry.error,
            original_name=entry.name,
            content_type=guess_mime(entry.name) or "application/octet-stream",
            kind=ReadAssetKind.ATTACHMENT,
            checksum=compute_content_checksum_sha256(entry.content)
            if entry.content is not None
            else None,
            page_index=entry.index,
            bytes_b64=base64.b64encode(entry.content).decode("ascii")
            if entry.content is not None
            else None,
        )
        pages.append(
            UniversalPage(
                index=entry.index,
                label=entry.name,
                text=text,
                content_mode=ContentMode.FULL,
                nested=[item],
            )
        )
    return FileExtract(
        file_id=ref.file_id,
        file_name=ref.original_name,
        source_checksum=checksum,
        kind=FileReadKind.ARCHIVE,
        mime_type=ext_to_mime(Path(ref.original_name).suffix.lower()),
        read_lane=ReadLane.TEXT,
        page_layout=PageLayout(
            kind=PageLayoutKind.NATIVE, pages_total=len(entries), page_size=0, unit="entry"
        ),
        content_chars_total=sum(len(f"{entry.name} · {entry.size} B") for entry in entries),
        warnings=[f"entry-{entry.index}: {entry.error}" for entry in window if entry.error],
        pages=pages,
    )


async def read_resolved(
    reader: FileReader, ref: FileRef, raw: bytes | None, args: ReadFileArgs, selection: FileSelection | None,
) -> FileExtract:
    """Selection has already passed the root version and archive path checks."""
    if selection and selection.ocr_id:
        payload = await FilePageText.load(selection)
        if payload is None:
            raise FileReadError("Recognized page unavailable for this source")
        return FileExtract.model_validate_json(payload)
    if raw is not None:
        return await reader.read(raw, args, file_name=ref.original_name)
    return await reader.read(ref, args)


async def _pin_recognized_pages(extract: FileExtract, result: FileResult, source: FileSelection) -> None:
    """Persist only complete, rendered OCR pages. Never keep bytes, prompts or summaries."""
    for item in result.results:
        if (
            item.content_mode not in (ContentMode.VISION, ContentMode.HYBRID)
            or item.truncated or item.offset or not item.result.strip()
        ):
            continue
        address = source.model_copy(update={"page_start": item.page, "page_end": item.page})
        page = UniversalPage(
            index=item.page, label=item.label, content_mode=item.content_mode, text=item.result,
        )
        snapshot = extract.model_copy(update={
            "pages": [page], "warnings": [], "content_chars_total": len(item.result),
        })
        item.ocr_ref = await FilePageText.pin(address, snapshot.model_dump_json())
        if item.ocr_ref is None:
            raise FileReadError("File version changed during recognition")


async def resolve_selection(
    reader: FileReader, root: FileRef, selection: FileSelection, limits: ArchiveBudget, *, for_read: bool = False,
) -> tuple[FileRef, bytes | None]:
    if selection.file_id != root.file_id:
        raise FileReadError("Selection does not match file")
    if selection.checksum and selection.checksum != root.checksum:
        raise FileReadError("File version changed")
    if not selection.path:
        return root, None
    if not selection.checksum:
        raise FileReadError("Nested paths require the root checksum")
    ref, raw, name = await file_ref_from_source(reader, root)
    if compute_content_checksum_sha256(raw) != selection.checksum:
        raise FileReadError("File version changed")
    for anchor in selection.path:
        kind = reader.recognize_file_type(file_name=name, head=raw[:8192]).detected_kind
        if kind == FileReadKind.ARCHIVE:
            index = entry_index(anchor)
            entries = await asyncio.to_thread(
                read_archive, raw, limits, name=name, start=index, end=index, expand=1
            )
            if index < len(entries) and (error := entries[index].error):
                raise FileReadError(error)
            if index >= len(entries) or entries[index].content is None:
                raise FileReadError("Unknown archive entry")
            entry = entries[index]
            assert entry.content is not None
            raw = entry.content
            if for_read and name.lower().endswith(".md.zip") and entry.name == "index.md":
                destinations: dict[str, str] = {}
                for sibling in entries:
                    if sibling.name.startswith("assets/") and not sibling.error:
                        if sibling.name in destinations:
                            raise FileReadError("Ambiguous Markdown asset")
                        destinations[sibling.name] = file_uri(selection.model_copy(update={
                            "path": [*selection.path[:-1], f"entry-{sibling.index}"],
                        }))
                try:
                    raw = rewrite_image_paths(raw.decode("utf-8"), destinations).encode()
                except UnicodeDecodeError as exc:
                    raise FileReadError("Expected UTF-8 Markdown") from exc
            name = entry.name
        else:
            if kind not in (FileReadKind.PDF, FileReadKind.OFFICE, FileReadKind.SPREADSHEET):
                raise FileReadError("File has no readable children")
            page = int(anchor.split("_", 1)[0].removeprefix("p"))
            parent = await reader.read(
                raw, ReadFileArgs(page_start=page, page_end=page), file_name=name
            )
            child = next((n for p in parent.pages for n in p.nested if n.anchor == anchor), None)
            if child is None or child.kind == ReadAssetKind.PAGE_RASTER:
                raise FileReadError("Unknown nested file")
            raw = nested_bytes(child)
            limits.reserve(entries=1, size=len(raw))
            name = child.original_name
            if child.kind != ReadAssetKind.ATTACHMENT:
                name += "." + _asset_extension(child.content_type)
        ref, raw, name = await file_ref_from_source(reader, raw, file_name=name)
        ref.checksum = compute_content_checksum_sha256(raw)
    return ref, raw


async def _overview(
    reader: FileReader, ref: FileRef, budget: int, raw: bytes | None = None
) -> FileResult:
    """Metadata only. Never build a full extract or trigger OCR/STT on a preview."""
    kind = reader.recognize_file_type(file_name=ref.original_name).detected_kind
    layout = PageLayout(kind=PageLayoutKind.NATIVE, pages_total=None, page_size=0)
    checksum = ref.checksum
    warnings: list[str] = []
    suffix = Path(ref.original_name).suffix.lower()
    if kind == FileReadKind.IMAGE:
        layout.unit = "image"
        layout.pages_total = 1
    elif kind in (FileReadKind.PDF, FileReadKind.ARCHIVE) or suffix in {".xlsx", ".pptx", ".ods", ".odp"}:
        if raw is None:
            _, raw, _ = await file_ref_from_source(reader, ref)
        checksum = compute_content_checksum_sha256(raw)
        if ref.checksum and checksum != ref.checksum:
            raise FileReadError("File version changed")
        try:
            if suffix in {".xlsx", ".pptx", ".ods", ".odp"}:
                layout.unit = "sheet" if kind == FileReadKind.SPREADSHEET else "slide"
                if suffix in {".ods", ".odp"}:
                    layout.pages_total = len(await asyncio.to_thread(opendocument_units, raw, suffix))
                else:
                    layout.pages_total = len(await asyncio.to_thread(office_units, raw, suffix))
            elif kind == FileReadKind.ARCHIVE:
                layout.unit = "entry"
                layout.pages_total = len(
                    await asyncio.to_thread(read_archive, raw, ArchiveBudget(), name=ref.original_name)
                )
            else:
                layout.pages_total = await asyncio.to_thread(pdf_page_count, raw)
        except (RuntimeError, ValueError) as exc:
            raise FileReadError("Cannot read document metadata") from exc
    elif kind == FileReadKind.SPREADSHEET:
        layout.unit = "sheet"
    elif kind in {FileReadKind.AUDIO, FileReadKind.VIDEO}:
        if raw is None:
            _, raw, _ = await file_ref_from_source(reader, ref)
        checksum = compute_content_checksum_sha256(raw)
        if ref.checksum and checksum != ref.checksum:
            raise FileReadError("File version changed")
        layout, _ = await media_layout(raw, ref.original_name)
    elif suffix == ".ppt":
        layout.unit = "slide"
    else:
        layout.kind = PageLayoutKind.VIRTUAL
        layout.page_size = DEFAULT_VIRTUAL_PAGE_SIZE
    if layout.pages_total is None:
        warnings.append("Число единиц неизвестно без разбора содержимого")
    result = f"# {ref.original_name}\n\n{ref.content_type} · {ref.file_size} B"[:budget]
    return FileResult(
        file_name=ref.original_name,
        file_id=ref.file_id,
        success=True,
        mode="overview",
        kind=kind,
        mime_type=ref.content_type,
        source_checksum=checksum,
        read_lane=ReadLane.TEXT,
        page_layout=layout,
        pages_total=layout.pages_total,
        complete=True,
        stop_reason=StopReason.COMPLETE,
        warnings=warnings,
        results=[
            PageResult(
                page=0,
                label="overview",
                content_mode=ContentMode.OVERVIEW,
                span_chars=len(result),
                result=result,
            )
        ]
        if result
        else [],
        continuation=Continuation(file_id=ref.file_id),
    )


def _tree_stats(nodes: list[NestedContent]) -> tuple[int, int, int]:
    unexpanded = failed = omitted = 0
    for node in nodes:
        if node.status == "expanded":
            pending, errors, skipped = _tree_stats(node.children)
            unexpanded += pending
            failed += errors
            omitted += skipped
        else:
            unexpanded += 1
            failed += int(node.status == "failed")
            omitted += int(node.status == "omitted")
    return unexpanded, failed, omitted


async def read_files_to_envelope(
    file_refs: Sequence[FileRef],
    args: ReadFileArgs,
    *,
    tool_name: str,
    summary_turn: ProxyTurn | None = None,
    archive_budget: ArchiveBudget | None = None,
) -> ReadFileEnvelope:
    total_files = len(file_refs)
    if args.refs and len(args.refs) != total_files:
        raise ValueError("Selection does not match input files")
    request_args = args
    if not total_files:
        raise ValueError("No files selected")
    if 0 < args.budget < total_files:
        raise ValueError("Provide at least one character per file or use budget=0 for overview")
    per_file_budget, remainder = divmod(args.budget, total_files)
    carryover = 0

    reader = FileReader()
    files: list[FileResult] = []
    limits = archive_budget if archive_budget is not None else ArchiveBudget()
    for index, file_ref in enumerate(file_refs):
        file_budget = per_file_budget + carryover + int(index < remainder)
        carryover = 0
        args = request_args
        root = file_ref
        try:
            raw = None
            path: list[str] = []
            selection = None
            if args.refs:
                selection = args.refs[index]
                path = selection.path
                file_ref, raw = await resolve_selection(reader, root, selection, limits, for_read=True)
                args = args.model_copy(
                    update={
                        "refs": [],
                        "page_start": selection.page_start,
                        "page_end": selection.page_end,
                    }
                )
            if args.mode == "overview" or args.budget == 0:
                overview = await _overview(reader, file_ref, file_budget, raw)
                overview.status = "complete"
                overview.coverage = ReadCoverage(scope_complete=True)
                if root.file_id:
                    overview.ref = FileSelection(
                        file_id=root.file_id,
                        checksum=root.checksum if path else overview.source_checksum,
                        path=path,
                    )
                overview.path = path
                overview.file_id = root.file_id
                files.append(overview)
                carryover = file_budget - sum(r.span_chars for r in overview.results)
                continue
            async with traced_operation(
                "core.files.reader.read",
                operation_category="files",
                extra_attributes={
                    tattr.ATTR_FILES_FILE_NAME: file_ref.original_name,
                    tattr.ATTR_FILES_FILE_ID: _file_id_of(file_ref),
                },
            ) as read_span:
                if ext_to_category(Path(file_ref.original_name).suffix.lower()) == FileCategory.ARCHIVE:
                    if raw is None:
                        _, raw, _ = await file_ref_from_source(reader, file_ref)
                    extract = await _archive_extract(
                        raw, file_ref, args, limits, window_size=args.max_nested
                    )
                else:
                    extract = await read_resolved(reader, file_ref, raw, args, selection)
                current_ref = selection
                if root.file_id and not (selection and selection.ocr_id):
                    current_ref = FileSelection(
                        file_id=root.file_id,
                        checksum=root.checksum if path else extract.source_checksum,
                        path=path,
                        page_start=args.page_start,
                        page_end=args.page_end,
                    )
                async with traced_operation(
                    "core.files.reader.nested",
                    operation_category="files",
                    extra_attributes={
                        tattr.ATTR_FILES_FILE_NAME: extract.file_name,
                        tattr.ATTR_FILES_FILE_ID: extract.file_id,
                        tattr.ATTR_FILES_ASSETS_COUNT: sum(
                            len(page.nested) for page in extract.pages
                        ),
                    },
                ):
                    extract, nested, recursive_texts, omitted, warn = await _deliver_nested(
                        extract, args, limits=limits, parent=current_ref
                    )
                async with traced_operation(
                    "core.files.reader.render",
                    operation_category="files",
                    extra_attributes={
                        tattr.ATTR_FILES_FILE_NAME: extract.file_name,
                        tattr.ATTR_FILES_FILE_ID: extract.file_id,
                        tattr.ATTR_FILES_PAGES_COUNT: extract.page_layout.count,
                    },
                ):
                    file_result = await render_file_result(
                        extract,
                        args,
                        summary_turn=summary_turn.part(index) if summary_turn else None,
                        tool_name=tool_name,
                        budget=file_budget,
                        source=current_ref,
                        nested=nested,
                        recursive_texts=recursive_texts,
                        omitted_anchors=omitted,
                    )
                if current_ref and args.pin_ocr:
                    await _pin_recognized_pages(extract, file_result, current_ref)
                file_result.ref = current_ref
                file_result.path = path
                file_result.file_id = root.file_id
                file_result.continuation.file_id = root.file_id
                read_span.set_attribute(tattr.ATTR_FILES_NESTED_COUNT, len(file_result.nested))
                read_span.set_attribute(
                    tattr.ATTR_FILES_NESTED_BYTES,
                    sum(len(item.bytes_b64 or "") for item in file_result.nested),
                )
                read_span.set_attribute(
                    tattr.ATTR_FILES_CHARS,
                    sum(item.span_chars for item in file_result.results),
                )
            if warn:
                file_result.warnings = list(dict.fromkeys([*file_result.warnings, *warn]))
        except (FileReadError, ValueError) as exc:
            files.append(failed_file_result(_file_id_of(root), str(exc), name=_display_name(root)))
            continue
        skipped, failures, omitted_count = _tree_stats(nested)
        incomplete = (
            bool(omitted_count or failures)
            or extract.kind == FileReadKind.VIDEO
            or file_result.stop_reason == StopReason.OUT_OF_RANGE
            or bool(args.max_depth and skipped and args.image_mode != "refs")
        )
        if not args.allow_models and (
            extract.kind == FileReadKind.IMAGE
            or any(
                not page.text.strip() and any(
                    block.kind == ExtractBlockKind.FIGURE for block in page.blocks
                )
                for page in extract.pages
            )
        ):
            incomplete = True
            file_result.warnings.append("Распознавание отключено. Доступен только текстовый слой.")
        incomplete = incomplete or any(
            "парол" in warning.lower() or "encrypted" in warning.lower()
            for warning in file_result.warnings
        )
        if file_result.truncated:
            file_result.status = "more"
        elif incomplete:
            file_result.status = "partial"
        else:
            file_result.status = "complete"
        file_result.coverage = ReadCoverage(
            scope_complete=file_result.status == "complete",
            tree_complete=file_result.status == "complete"
            and not skipped
            and not (extract.kind == FileReadKind.IMAGE and extract.read_lane == ReadLane.TEXT)
            and args.page_start == 0
            and not args.page_offset
            and file_result.complete
            and not file_result.page_summarizations_used,
            unexpanded=skipped if file_result.complete and args.page_start == 0 else None,
            failed=failures,
        )
        used = sum(r.span_chars for r in file_result.results)
        carryover = max(file_budget - used, 0)
        files.append(file_result)

    result_chars_returned = sum(r.span_chars for file_result in files for r in file_result.results)

    return ReadFileEnvelope(
        success=all(item.success for item in files),
        tool=tool_name,
        files_processed=len(files),
        names=list(args.names),
        budget=args.budget,
        result_chars_returned=result_chars_returned,
        files=files,
        warnings=[],
    )


class FileReader(FileDecoder):
    """Canonical file reader. All public reads return a structured extract."""

    async def read(
        self,
        source: SourceInput | FileRefSource,
        args: ReadFileArgs,
        *,
        file_name: str | None = None,
        file_id: str | None = None,
    ) -> FileExtract:
        if isinstance(source, FileRef):
            source_input: SourceInput | FileRef = source
        elif is_file_ref_source(source):
            source_input = FileRef.model_validate(source)
        else:
            source_input = source
        file_ref, resolved_raw, resolved_name = await file_ref_from_source(
            self,
            source_input,
            file_name=file_name,
            file_id=file_id,
        )
        return await _get_or_extract(
            file_ref,
            args,
            forced_lane=args.forced_lane,
            resolved_raw=resolved_raw,
            resolved_name=resolved_name,
        )
