"""Адрес платформы в клиенте Linnex Agent — только `primary_platform_domain` из `conf.json`.

Ядро получает его на сборке (`desktop/crates/linnex-core/build.rs` → `brand::DEFAULT_HOST`), окно —
из сессии Rust; литерал домена в исходниках клиента — второй источник правды. Чужой домен
`linnex.ru` запрещён и во всём фронтенде: однажды компаньон вёл на него вход.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

TAURI_CONF = REPO_ROOT / "desktop/src-tauri/tauri.conf.json"
UPDATER_MANIFEST_PATH = "/api/public/desktop/releases/latest.json"

CLIENT_ROOTS = (
    "desktop/crates",
    "desktop/src-tauri/src",
    "apps/frontend/ui/companion",
)
FRONTEND_ROOTS = (
    "apps/frontend/ui",
    "core/frontend/static/lib",
)
SOURCE_SUFFIXES = {".ts", ".rs", ".js"}
SKIP_PARTS = ("/node_modules/", "/target/", "/ui-dist/")
FOREIGN_DOMAIN = "linnex.ru"


def _sources(root: str) -> list[Path]:
    base = REPO_ROOT / root
    return [
        path
        for path in sorted(base.rglob("*"))
        if path.is_file()
        and path.suffix in SOURCE_SUFFIXES
        and not any(part in path.as_posix() for part in SKIP_PARTS)
    ]


def _hits(paths: list[Path], needle: str) -> list[str]:
    hits: list[str] = []
    for path in paths:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if needle in line:
                hits.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: {line.strip()[:100]}")
    return hits


def main() -> int:
    conf = json.loads((REPO_ROOT / "conf.json").read_text(encoding="utf-8"))
    primary_domain = conf["primary_platform_domain"]
    errors = [
        f"{hit} — адрес платформы клиента берётся из conf.json (brand::DEFAULT_HOST)"
        for root in CLIENT_ROOTS
        for hit in _hits(_sources(root), primary_domain)
    ]
    errors += [
        f"{hit} — {FOREIGN_DOMAIN} платформе не принадлежит"
        for root in FRONTEND_ROOTS + CLIENT_ROOTS
        for hit in _hits(_sources(root), FOREIGN_DOMAIN)
    ]

    # Tauri updater требует absolute URL на этапе runtime плагина. Это не runtime
    # host платформы, а контролируемый публичный distribution endpoint; он обязан
    # указывать на backend proxy primary domain, а не на artifact hosting.
    tauri_conf = json.loads(TAURI_CONF.read_text(encoding="utf-8"))
    endpoints = tauri_conf.get("plugins", {}).get("updater", {}).get("endpoints")
    expected_endpoint = f"https://{primary_domain}{UPDATER_MANIFEST_PATH}"
    if endpoints != [expected_endpoint]:
        errors.append(
            "desktop/src-tauri/tauri.conf.json: plugins.updater.endpoints — "
            f"только [{expected_endpoint}]"
        )
    return report("prod_host_canon", errors)


if __name__ == "__main__":
    sys.exit(main())
