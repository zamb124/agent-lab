"""S3-клиент и aiobotocore живут только в core/files/object_store."""

from __future__ import annotations

import sys

from scripts.gates.kit import REPO_ROOT as ROOT

ALLOWED = ROOT / "core" / "files" / "object_store"
SCAN = (ROOT / "core", ROOT / "apps")
NEEDLES = ("S3ClientFactory", "import aiobotocore", "from aiobotocore")


def main() -> int:
    violations: list[str] = []
    for base in SCAN:
        for path in base.rglob("*.py"):
            if ALLOWED in path.parents or path == ALLOWED:
                continue
            text = path.read_text(encoding="utf-8")
            for needle in NEEDLES:
                if needle in text:
                    violations.append(f"{path.relative_to(ROOT)}: {needle}")
    if violations:
        print("object store canon: S3 client leaked outside core/files/object_store", file=sys.stderr)
        for line in violations:
            print(line, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
