"""Снимок файлов для локального испытания Kata."""

from pathlib import Path

import pytest

from scripts.testing.sandbox_kata import read_project


def test_project_preserves_nested_paths_bytes_and_empty_files(tmp_path: Path) -> None:
    root = tmp_path / "source"
    (root / "код").mkdir(parents=True)
    _ = (root / "код/start").write_bytes(b"\x00\x80\xff")
    _ = (root / "sandbox.toml").write_bytes(b"")
    files = read_project(root)
    _ = root.rename(tmp_path / "moved")
    assert files == {"код/start": b"\x00\x80\xff", "sandbox.toml": b""}


@pytest.mark.parametrize("entry", [".git", ".env", "linked-file", "linked-dir"])
def test_project_rejects_unexpected_entries(tmp_path: Path, entry: str) -> None:
    root = tmp_path / "source"
    root.mkdir()
    outside = tmp_path / "outside"
    _ = outside.write_bytes(b"external")
    path = root / entry
    if entry == "linked-file":
        path.symlink_to(outside)
    elif entry == "linked-dir":
        path.symlink_to(tmp_path)
    elif entry == ".git":
        path.mkdir()
    else:
        path.touch()
    with pytest.raises(ValueError, match="unexpected project entry"):
        _ = read_project(root)


def test_project_limit_applies_to_the_whole_tree(tmp_path: Path) -> None:
    for name in ("a", "b"):
        with (tmp_path / name).open("wb") as output:
            _ = output.truncate((25 << 20) + 1)
    with pytest.raises(ValueError, match="50 MiB"):
        _ = read_project(tmp_path)
