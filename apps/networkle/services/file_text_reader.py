"""
Извлечение полного текста из файла в shared storage (канонический FileReader.read).
"""

from __future__ import annotations

from core.files.models import FileRecord
from core.files.reader import FileReader
from core.files.reader.markdown import extract_markdown
from core.files.reader.models import ReadFileArgs
from core.files.reader.service import read_stored_file_by_id, read_stored_file_record


async def load_text_from_stored_file_id(file_id: str) -> str:
    raw, name = await read_stored_file_by_id(file_id)
    return await _extract_text(raw, name, file_id=file_id)


async def load_attachment_text(record: FileRecord) -> str:
    raw, name = await read_stored_file_record(record)
    return await _extract_text(raw, name, file_id=record.file_id)


async def _extract_text(raw: bytes, file_name: str, *, file_id: str) -> str:
    """Извлечь текст из байтов файла (без чтения из storage)."""
    if not raw:
        raise ValueError("raw file bytes empty")
    nm = file_name.strip() or "file"
    reader = FileReader()
    extract = await reader.read(raw, ReadFileArgs(image_mode="ocr"), file_name=nm, file_id=file_id)
    return extract_markdown(extract)
