"""The mirror must match Git blobs even when a replacement has the same length."""

from pathlib import Path

import pytest

from scripts.generate.example_docs import TreeEntry, example_blobs, matching_sizes

# Git blob ID of b"hello\n".
HELLO = "ce013625030ba8dba906f756967f9e9ca394464a"


def test_corpus_tree_keeps_only_files_under_example_docs() -> None:
    directory = TreeEntry(path="example-docs/pdf", mode="040000", type="tree", sha=HELLO)
    sample = TreeEntry(path="example-docs/pdf/file one.pdf", mode="100644", type="blob", sha=HELLO)
    outside = TreeEntry(path="example-docs-other/sample", mode="100644", type="blob", sha=HELLO)
    assert example_blobs([directory, sample, outside]) == {"pdf/file one.pdf": HELLO}
    with pytest.raises(ValueError, match="Empty"):
        _ = example_blobs([directory, outside])
    with pytest.raises(ValueError, match="Invalid"):
        _ = example_blobs([sample, sample])


@pytest.mark.parametrize(("path", "mode", "oid"), [
    ("../other", "100644", HELLO),
    ("/absolute", "100644", HELLO),
    ("link", "120000", HELLO),
    ("file", "100644", "incomplete"),
])
def test_corpus_rejects_invalid_entries(path: str, mode: str, oid: str) -> None:
    entry = TreeEntry(path=f"example-docs/{path}", mode=mode, type="blob", sha=oid)
    with pytest.raises(ValueError, match="Invalid"):
        _ = example_blobs([entry])


def test_corpus_matches_only_exact_files(tmp_path: Path) -> None:
    _ = (tmp_path / "original file").write_bytes(b"hello\n")
    _ = (tmp_path / "modified").write_bytes(b"world\n")
    blobs = {"original file": HELLO, "modified": HELLO, "missing": HELLO}
    assert matching_sizes(tmp_path, blobs) == {"original file": 6}


def test_corpus_rejects_symlinks(tmp_path: Path) -> None:
    (tmp_path / "link").symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="Invalid local example-docs path"):
        _ = matching_sizes(tmp_path, {"link": HELLO})
