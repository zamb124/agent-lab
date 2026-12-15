"""
Извлечение полного текста из файла в shared storage (канонический FileReader.read).
"""

from __future__ import annotations

from core.files.reader import FileReader
from core.files.reader.markdown import extract_markdown
from core.files.reader.models import ReadFileArgs
from core.files.reader.service import read_stored_file_by_id


async def load_text_from_stored_file_id(file_id: str) -> str:
    text, _ = await load_text_and_name_from_stored_file_id(file_id)
    return text


async def load_text_and_name_from_stored_file_id(file_id: str) -> tuple[str, str]:
    """Извлечь текст и оригинальное имя файла из shared storage по file_id."""
    fid = str(file_id).strip()
    if not fid:
        raise ValueError("file_id is empty")
    raw, name = await read_stored_file_by_id(fid)
    reader = FileReader()
    extract = await reader.read(raw, ReadFileArgs(image_mode="ocr"), file_name=name, file_id=fid)
    return extract_markdown(extract), name


async def load_text_from_bytes(raw: bytes, file_name: str) -> str:
    """Извлечь текст из байтов файла (без чтения из storage)."""
    data = bytes(raw)
    if len(data) == 0:
        raise ValueError("raw file bytes empty")
    nm = str(file_name).strip() if file_name else "file"
    reader = FileReader()
    extract = await reader.read(data, ReadFileArgs(image_mode="ocr"), file_name=nm)
    return extract_markdown(extract)
