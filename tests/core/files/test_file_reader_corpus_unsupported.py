"""Негативные тесты FileReader: зашифрованные / пустые / нечитаемые файлы из корпуса.

Каждый вызов FileReader.read() должен поднимать FileReadError — движок сообщает об ошибке явно,
не возвращает пустой результат.
"""

from __future__ import annotations

import pytest

from core.files.reader import FileReader, FileReadError
from core.files.reader.models import ReadFileArgs
from tests.core.files.corpus.manifest import NEGATIVE, CorpusFile


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entry",
    NEGATIVE,
    ids=lambda entry: entry.relative_path,
)
@pytest.mark.timeout(60)
async def test_unsupported_file_raises_file_read_error(entry: CorpusFile) -> None:
    """Нечитаемые файлы должны поднимать FileReadError через канонический read()."""
    raw = entry.path.read_bytes()
    reader = FileReader()
    read_args = ReadFileArgs(page_end=-1, vision_prompt="")

    with pytest.raises(FileReadError):
        await reader.read(raw, read_args, file_name=entry.path.name)


@pytest.mark.asyncio
async def test_damaged_workbook_fails_instead_of_returning_an_empty_sheet() -> None:
    with pytest.raises(FileReadError):
        await FileReader().read(b"PK\x03\x04truncated", ReadFileArgs(), file_name="damaged.xlsx")
