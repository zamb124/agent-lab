"""Повторный разбор последнего живого тайминга: python -m scripts.testing.timing_report."""

from __future__ import annotations

import sys
from pathlib import Path

from scripts.testing.paths import RUN_DIR
from tests.timing.report import load_merged, render_text


def main(argv: list[str] | None = None) -> None:
    arguments = sys.argv[1:] if argv is None else argv
    explicit = _directory_argument(arguments)
    _ = print(render_text(load_merged(str(resolve_merged(explicit)))))


def resolve_merged(explicit: Path | None) -> Path:
    if explicit is not None:
        path = explicit / "merged.json" if explicit.is_dir() else explicit
        if not path.is_file():
            raise SystemExit(f"missing {path}")
        return path
    found = sorted(
        RUN_DIR.glob("platform_test_timing_*/merged.json"),
        key=lambda item: item.stat().st_mtime,
    )
    if not found:
        raise SystemExit("no /tmp/platform_test_timing_*/merged.json")
    return found[-1]


def _directory_argument(arguments: list[str]) -> Path | None:
    if not arguments:
        return None
    if len(arguments) == 2 and arguments[0] == "--dir":
        return Path(arguments[1])
    raise SystemExit(
        "usage: python -m scripts.testing.timing_report [--dir PATH]"
    )


if __name__ == "__main__":
    main()
