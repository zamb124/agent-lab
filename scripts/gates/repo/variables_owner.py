"""API переменных живёт только у сервиса secrets.

Маршрут `/variables` объявляется только в `apps/secrets/api/`; UI-фабрика переменных — только
с префиксом `secrets/` (configuration.mdc § Секреты и переменные).
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

_OWNER_API = "apps/secrets/api/"
_SKIP_PARTS = frozenset({"__pycache__", "node_modules", "ui-dist", "embed-dist"})
_ROUTE_RE = re.compile(r"""(?:prefix\s*=\s*|@\w+\.(?:get|post|put|patch|delete)\(\s*)["'][^"']*/variables\b""")
_FACTORY_RE = re.compile(r"""name:\s*['"](?!secrets/)[a-z_]+/variables?\w*['"]""")


def route_errors(label: str, source: str) -> list[str]:
    if label.startswith(_OWNER_API):
        return []
    return [f"{label}: маршрут переменных вне {_OWNER_API}" for _ in _ROUTE_RE.finditer(source)]


def factory_errors(label: str, source: str) -> list[str]:
    return [
        f"{label}: фабрика {match.group(0)} — переменные только у фабрик secrets/*"
        for match in _FACTORY_RE.finditer(source)
    ]


def collect_errors(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    for top in ("apps", "core"):
        for path in sorted((root / top).rglob("*")):
            if not path.is_file() or _SKIP_PARTS & set(path.parts):
                continue
            label = path.relative_to(root).as_posix()
            if path.suffix == ".py":
                errors.extend(route_errors(label, path.read_text(encoding="utf-8")))
            elif path.suffix == ".ts" and not path.name.endswith(".gen.ts"):
                errors.extend(factory_errors(label, path.read_text(encoding="utf-8")))
    return errors


def main() -> int:
    return report("variables_owner", collect_errors())


if __name__ == "__main__":
    raise SystemExit(main())
