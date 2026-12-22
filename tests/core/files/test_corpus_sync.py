"""Проверка наличия файлов корпуса example-docs (sync с Unstructured GitHub)."""

from __future__ import annotations

import pytest

from scripts.testing.corpus import example_tree
from tests.core.files.corpus.manifest import (
    CORPUS,
    CORPUS_DIR,
    READER_REMOTE_PATHS,
    UPSTREAM_PATHS,
    missing_positive_extensions,
)


@pytest.fixture(scope="session")
def upstream_files() -> dict[str, int]:
    return example_tree()


def test_all_registered_formats_have_positive_local_files() -> None:
    assert missing_positive_extensions() == []


def test_corpus_manifest_files_exist_on_disk() -> None:
    missing = [entry.relative_path for entry in CORPUS if not entry.path.exists()]
    assert missing == [], (
        "Отсутствуют файлы корпуса. Запустите: make sync-example-docs\n"
        + "\n".join(missing[:20])
        + (f"\n... ещё {len(missing) - 20}" if len(missing) > 20 else "")
    )


def test_corpus_manifest_covers_all_reader_files() -> None:
    assert UPSTREAM_PATHS == READER_REMOTE_PATHS


@pytest.mark.network
@pytest.mark.timeout(120)
def test_corpus_local_matches_github_tree(upstream_files: dict[str, int]) -> None:
    mismatches: list[str] = []
    for rel, expected_size in upstream_files.items():
        local_path = CORPUS_DIR / rel
        assert local_path.is_file(), f"Missing corpus file: {rel}"
        actual_size = local_path.stat().st_size
        if actual_size != expected_size:
            mismatches.append(f"{rel}: local={actual_size}, remote={expected_size}")
    assert not mismatches, "\n".join(mismatches[:20])


@pytest.mark.network
@pytest.mark.timeout(120)
def test_example_docs_github_tree_reachable(upstream_files: dict[str, int]) -> None:
    remote_count = len(upstream_files)
    local_count = sum(
        1
        for path in CORPUS_DIR.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    )
    assert remote_count == local_count, (
        f"Локальный корпус ({local_count}) != remote tree ({remote_count}); "
        "запустите make sync-example-docs"
    )
