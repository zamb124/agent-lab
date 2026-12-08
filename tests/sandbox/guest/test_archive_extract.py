"""Распаковка архивов code_agent: zip/tar.gz, single-root strip, защита от traversal."""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from apps.flows.src.services.code_agent_source_service import (
    _extract_archive,
    _strip_single_root_dir,
)


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buf.getvalue()


def _targz_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_extract_zip_flat(tmp_path: Path) -> None:
    payload = _zip_bytes({"main.py": b"print(1)", "requirements.txt": b"httpx"})
    dest = tmp_path / "out"
    dest.mkdir()
    _extract_archive(payload, dest)
    assert (dest / "main.py").read_bytes() == b"print(1)"
    assert (dest / "requirements.txt").exists()


def test_extract_zip_rejects_traversal(tmp_path: Path) -> None:
    payload = _zip_bytes({"../evil.py": b"x"})
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(ValueError, match="unsafe"):
        _extract_archive(payload, dest)
    assert not (tmp_path / "evil.py").exists()


def test_extract_targz(tmp_path: Path) -> None:
    payload = _targz_bytes({"repo-main/go.mod": b"module x", "repo-main/main.go": b"package main"})
    dest = tmp_path / "out"
    dest.mkdir()
    _extract_archive(payload, dest)
    assert (dest / "repo-main" / "go.mod").exists()


def test_extract_unknown_format_raises(tmp_path: Path) -> None:
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(ValueError, match="zip or tar.gz"):
        _extract_archive(b"not an archive at all", dest)


def test_strip_single_root_dir_github_style(tmp_path: Path) -> None:
    nested = tmp_path / "repo-main"
    nested.mkdir()
    (nested / "main.py").write_bytes(b"x")
    stripped = _strip_single_root_dir(tmp_path)
    assert stripped == nested


def test_strip_single_root_keeps_flat(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_bytes(b"x")
    (tmp_path / "lib").mkdir()
    assert _strip_single_root_dir(tmp_path) == tmp_path


def test_github_zip_end_to_end_detection_shape(tmp_path: Path) -> None:
    """GitHub zip (repo-main/ корень) после strip даёт манифесты в корне — детект сработает."""
    payload = _zip_bytes(
        {
            "coolagent-main/pyproject.toml": b"[project]\nname='x'\n",
            "coolagent-main/main.py": b"print(1)\n",
        }
    )
    dest = tmp_path / "out"
    dest.mkdir()
    _extract_archive(payload, dest)
    root = _strip_single_root_dir(dest)
    assert (root / "pyproject.toml").exists()
    assert (root / "main.py").exists()
