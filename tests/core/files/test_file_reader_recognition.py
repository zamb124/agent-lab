"""Гарантия: каждое расширение в FILE_TYPE_REGISTRY распознаётся в правильный FileReadKind.

Тест не читает файл целиком — только recognize_file_type(file_name=...).
Это статический инвариант: добавил расширение в реестр → обязан появиться
соответствующий маппинг в _kind_from_extension или через MIME-fallback.
"""

from __future__ import annotations

import pytest

from core.files.reader import FileReader
from core.files.types import FILE_TYPE_REGISTRY, FileTypeEntry
from tests.core.files.corpus.manifest import expected_kind


@pytest.mark.parametrize(
    "entry",
    list(FILE_TYPE_REGISTRY),
    ids=lambda e: e.extension,
)
def test_every_registry_extension_recognizes_to_correct_kind(entry: FileTypeEntry) -> None:
    """recognize_file_type(file_name=...) → ожидаемый FileReadKind."""
    reader = FileReader()
    info = reader.recognize_file_type(file_name=f"sample{entry.extension}")

    expected = expected_kind(entry.extension)
    assert info.detected_kind == expected, (
        f"Расширение {entry.extension!r} (категория {entry.category!r}): "
        f"recognize_file_type вернул {info.detected_kind!r}, "
        f"ожидали {expected!r}"
    )
