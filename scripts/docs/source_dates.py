"""Даты изменений документации из истории коммита, включая сборку из архива."""

import json
import subprocess
import sys


def source_dates(revision: str) -> dict[str, str]:
    history = subprocess.run(
        ["git", "-c", "core.quotepath=false", "log", "--no-renames", "--format=@%cs",
         "--name-only", revision, "--", "docs"],
        text=True, capture_output=True, check=True, timeout=90,
    )
    dates: dict[str, str] = {}
    day = ""
    for line in history.stdout.splitlines():
        if line.startswith("@"):
            day = line[1:]
        elif line.startswith("docs/"):
            _ = dates.setdefault(line, day)
    if not dates:
        raise ValueError("Missing documentation history")
    return dates


if __name__ == "__main__":
    json.dump(source_dates(sys.argv[1]), sys.stdout, ensure_ascii=False)
