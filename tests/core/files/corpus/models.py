"""Модели корпуса example-docs для FileReader-тестов."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from core.files.reader.models import FileReadKind

CORPUS_DIR = Path(__file__).parent.parent / "example-docs"

FORMATS_DIR = CORPUS_DIR.parent / "fixtures" / "formats"

READER_CORPUS_PREFIX_EXCLUDE = ("test_evaluate_files/",)


@dataclass(frozen=True)
class CorpusFile:
    relative_path: str
    expected_kind: FileReadKind
    expected_text_substring: str | None = None
    expected_min_pages: int = 1
    is_unsupported: bool = False
    uses_vision_llm: bool = False
    uses_mock_stt_tier: bool = False
    allows_empty_text: bool = False
    skip_reason: str | None = None

    directory: Path = CORPUS_DIR

    @property
    def path(self) -> Path:
        return self.directory / self.relative_path

    @property
    def publication_id(self) -> str:
        """Manifest files are immutable for the lifetime of a test run."""
        return hashlib.sha256(str(self.path).encode()).hexdigest()

    @property
    def share_extract(self) -> bool:
        return not (self.uses_mock_stt_tier or self.uses_vision_llm or self.expected_kind == FileReadKind.VIDEO)
