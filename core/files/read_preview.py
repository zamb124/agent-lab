"""
Текстовое превью файла из хранилища (канонический FileReader.read).
"""

from __future__ import annotations

from core.files.checksum import compute_content_checksum_sha256
from core.files.models import FilePreviewPage, FileReadPreviewResponse
from core.files.reader import FileReader
from core.files.reader.markdown import file_uri, markdown_pages, page_separator
from core.files.reader.models import FileReadKind, ReadFileArgs
from core.files.reader.service import read_stored_file_by_id
from core.files.selection import FileSelection

_PREVIEW_MAX_CHARS = 12_000


async def build_stored_file_text_preview(
    *, file_id: str, original_name: str
) -> FileReadPreviewResponse:
    raw, resolved_name = await read_stored_file_by_id(file_id)
    name = (original_name or "").strip() or resolved_name

    reader = FileReader()
    info = reader.recognize_file_type(file_name=name, head=raw[:8192])

    ref = FileSelection(file_id=file_id, checksum=compute_content_checksum_sha256(raw))
    if info.detected_kind in (FileReadKind.AUDIO, FileReadKind.VIDEO):
        return FileReadPreviewResponse(
            ref=ref,
            text=f"[{info.detected_kind.value}]({file_uri(ref)})",
            truncated=False,
            page_count=0,
            detected_kind=info.detected_kind.value,
            content_type=info.content_type,
            preview_note="Для расшифровки откройте файл с помощью read_file.",
        )

    extract = await reader.read(
        raw,
        ReadFileArgs(page_end=-1),
        file_name=name,
        file_id=file_id,
    )

    pages: list[FilePreviewPage] = []
    separator = page_separator(extract)
    chunks: list[str] = []
    size = 0
    truncated = False
    for index, body in markdown_pages(extract):
        if pages:
            chunks.append(separator)
            size += len(separator)
        if size > _PREVIEW_MAX_CHARS:
            truncated = True
            break
        visible = body[:_PREVIEW_MAX_CHARS - size]
        pages.append(FilePreviewPage(
            ref=ref.model_copy(update={"page_start": index, "page_end": index}),
            start=size, end=size + len(visible), full_length=len(body),
        ))
        chunks.append(visible)
        size += len(visible)
        if len(visible) < len(body):
            truncated = True
            break

    text = "".join(chunks)[:_PREVIEW_MAX_CHARS]
    return FileReadPreviewResponse(
        ref=ref, pages=pages,
        text=text,
        truncated=truncated,
        page_count=extract.page_layout.count,
        detected_kind=extract.kind.value,
        content_type=extract.mime_type,
        warnings=list(extract.warnings),
        preview_note="Для извлечения текста выберите распознавание изображения."
        if extract.kind == FileReadKind.IMAGE else None,
    )
