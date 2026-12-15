"""
Текстовое превью файла из хранилища (канонический FileReader.read).
"""

from __future__ import annotations

from core.files.checksum import compute_content_checksum_sha256
from core.files.models import FileReadPreviewResponse
from core.files.reader import FileReader
from core.files.reader.markdown import extract_markdown, file_uri
from core.files.reader.models import FileReadKind, FileSelection, ReadFileArgs
from core.files.reader.service import read_stored_file_by_id

_PREVIEW_MAX_CHARS = 12_000


async def build_stored_file_text_preview(
    *, file_id: str, original_name: str
) -> FileReadPreviewResponse:
    raw, resolved_name = await read_stored_file_by_id(file_id)
    name = (original_name or "").strip() or resolved_name

    reader = FileReader()
    info = reader.recognize_file_type(file_name=name, head=raw[:8192])

    if info.detected_kind in (FileReadKind.AUDIO, FileReadKind.VIDEO):
        ref = FileSelection(file_id=file_id, checksum=compute_content_checksum_sha256(raw))
        return FileReadPreviewResponse(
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

    full = extract_markdown(extract)
    truncated = len(full) > _PREVIEW_MAX_CHARS
    text = full[:_PREVIEW_MAX_CHARS] if truncated else full

    return FileReadPreviewResponse(
        text=text,
        truncated=truncated,
        page_count=extract.page_layout.count,
        detected_kind=extract.kind.value,
        content_type=extract.mime_type,
        warnings=list(extract.warnings),
        preview_note="Для извлечения текста выберите распознавание изображения."
        if extract.kind == FileReadKind.IMAGE else None,
    )
