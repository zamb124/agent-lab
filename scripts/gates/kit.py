"""Корень репозитория и единый отчёт нарушений гейта."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# Source scans must not race esbuild replacing its generated copies of the same modules.
_SOURCE_EXCLUDES = frozenset({"node_modules", "__pycache__", "ui-dist", "embed-dist"})


def source_files(
    dirs: tuple[str, ...], suffixes: set[str], *, exclude: frozenset[str], root: Path = REPO_ROOT,
) -> list[Path]:
    """Prune generated trees before descent, even while another build replaces them."""
    skip = _SOURCE_EXCLUDES | exclude
    files: list[Path] = []
    for directory in dirs:
        for parent, children, names in (root / directory).walk():
            children[:] = [name for name in children if name not in skip]
            for name in names:
                path = parent / name
                if path.suffix in suffixes and path.is_file():
                    files.append(path)
    return files


def report(name: str, errors: list[str]) -> int:
    if errors:
        print(f"{name}: FAIL", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        return 1
    print(f"{name}: OK")
    return 0
