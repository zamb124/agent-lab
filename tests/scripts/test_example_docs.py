"""The mirror must match Git blobs even when a replacement has the same length."""

from pathlib import Path

import pytest

from scripts.generate.example_docs import matching_sizes

# Git blob ID of b"hello\n".
HELLO = "ce013625030ba8dba906f756967f9e9ca394464a"


def test_corpus_matches_only_exact_files(tmp_path: Path) -> None:
    _ = (tmp_path / "original file").write_bytes(b"hello\n")
    _ = (tmp_path / "modified").write_bytes(b"world\n")
    blobs = dict.fromkeys(("original file", "modified", "missing"), HELLO)
    assert matching_sizes(tmp_path, blobs) == {"original file": 6}


def test_corpus_rejects_symlinks(tmp_path: Path) -> None:
    (tmp_path / "link").symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="Invalid local example-docs path"):
        _ = matching_sizes(tmp_path, {"link": HELLO})
