"""Контрольный набор FileReader. Синхронизация обновляет только зеркало Unstructured."""

from __future__ import annotations

from pathlib import Path

from core.files.reader.models import FileReadKind
from core.files.types import FILE_TYPE_REGISTRY, FileCategory, ext_to_category
from tests.core.files.corpus.manifest_generated import CORPUS as UPSTREAM_CORPUS
from tests.core.files.corpus.manifest_generated import READER_REMOTE_PATHS
from tests.core.files.corpus.models import (
    CORPUS_DIR,
    FORMATS_DIR,
    READER_CORPUS_PREFIX_EXCLUDE,
    CorpusFile,
)

_CATEGORY_TO_KIND: dict[FileCategory, FileReadKind] = {
    FileCategory.TEXT: FileReadKind.TEXT,
    FileCategory.PDF: FileReadKind.PDF,
    FileCategory.OFFICE_DOC: FileReadKind.OFFICE,
    FileCategory.SPREADSHEET: FileReadKind.SPREADSHEET,
    FileCategory.PRESENTATION: FileReadKind.OFFICE,
    FileCategory.IMAGE: FileReadKind.IMAGE,
    FileCategory.AUDIO: FileReadKind.AUDIO,
    FileCategory.VIDEO: FileReadKind.VIDEO,
    FileCategory.ARCHIVE: FileReadKind.ARCHIVE,
    FileCategory.EMAIL: FileReadKind.OFFICE,
    FileCategory.EBOOK: FileReadKind.OFFICE,
    FileCategory.VIZ: FileReadKind.TEXT,
    FileCategory.DATA_TABLE: FileReadKind.DATA_TABLE,
    FileCategory.SIGNATURE: FileReadKind.OFFICE,
}

_HTML_EXTENSIONS = frozenset({".html", ".htm"})


def expected_kind(extension: str) -> FileReadKind:
    category = ext_to_category(extension)
    if category is None:
        raise ValueError(f"Unregistered extension: {extension}")
    return FileReadKind.HTML if extension in _HTML_EXTENSIONS else _CATEGORY_TO_KIND[category]


def _local_example(path: Path) -> CorpusFile:
    kind = expected_kind(path.suffix)
    marker = {
        FileReadKind.IMAGE: "MOCK_VISION",
        FileReadKind.AUDIO: None,
        FileReadKind.VIDEO: None,
        FileReadKind.DATA_TABLE: f"golden_{path.suffix[1:]}",
        FileReadKind.ARCHIVE: path.stem if path.suffix == ".gz" else "a.txt",
    }.get(
        kind,
        "Linnex Fixture" if ext_to_category(path.suffix) == FileCategory.SIGNATURE else "invoice",
    )
    return CorpusFile(
        path.name,
        kind,
        expected_text_substring=marker,
        uses_vision_llm=kind == FileReadKind.IMAGE,
        uses_mock_stt_tier=kind in (FileReadKind.AUDIO, FileReadKind.VIDEO),
        directory=FORMATS_DIR,
    )


LOCAL_CORPUS = tuple(
    _local_example(path)
    for path in sorted(FORMATS_DIR.iterdir())
    if path.is_file() and not path.name.startswith(".")
)
CORPUS = UPSTREAM_CORPUS + LOCAL_CORPUS
POSITIVE = tuple(
    entry for entry in CORPUS if not entry.is_unsupported and entry.skip_reason is None
)
NEGATIVE = tuple(entry for entry in CORPUS if entry.is_unsupported)
SKIPPED = tuple(entry for entry in CORPUS if entry.skip_reason is not None)
UPSTREAM_PATHS = frozenset(entry.relative_path for entry in UPSTREAM_CORPUS)


def local_examples() -> dict[str, CorpusFile]:
    """Smallest non-empty, readable candidate per format for the offline check."""
    examples: dict[str, CorpusFile] = {}
    for entry in POSITIVE:
        path = entry.path
        if entry.allows_empty_text or not path.is_file() or not path.stat().st_size:
            continue
        with path.open("rb") as stream:
            if stream.read(64).startswith(b"version https://git-lfs.github.com/spec/v1"):
                continue
        ext = path.suffix.lower()
        if ext not in examples or path.stat().st_size < examples[ext].path.stat().st_size:
            examples[ext] = entry
    return examples


def missing_positive_extensions() -> list[str]:
    present = local_examples()
    return sorted(entry.extension for entry in FILE_TYPE_REGISTRY if entry.extension not in present)


__all__ = [
    "UPSTREAM_PATHS",
    "LOCAL_CORPUS",
    "UPSTREAM_CORPUS",
    "missing_positive_extensions",
    "local_examples",
    "expected_kind",
    "CORPUS",
    "CORPUS_DIR",
    "CorpusFile",
    "NEGATIVE",
    "POSITIVE",
    "READER_CORPUS_PREFIX_EXCLUDE",
    "READER_REMOTE_PATHS",
    "SKIPPED",
]
