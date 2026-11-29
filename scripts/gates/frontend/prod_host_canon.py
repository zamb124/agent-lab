"""Домен платформы — только linnex.io; linnex.ru в исходниках запрещён.

Пойманный инцидент: десктопный компаньон вёл логин и загрузку i18n на
linnex.ru — домен, который платформе не принадлежит вообще. Путаница с
alt-брендами (humanetic.ru и др.). Тесты это не ловили: сценарии гоняют
companion через dev-server, где fallback-хост не срабатывает никогда.
Канон — LINNEX_PROD_HOST в core/frontend/static/lib/utils/linnex-prod-host.ts.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCAN_ROOTS = (
    "apps/frontend/ui",
    "core/frontend/static/lib",
    "desktop/src-tauri/src",
    "desktop/crates",
)
SKIP_PARTS = ("/node_modules/", "/target/", "/ui-dist/")


def main() -> int:
    hits: list[str] = []
    for root in SCAN_ROOTS:
        base = ROOT / root
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in (".ts", ".tsx", ".rs", ".js"):
                continue
            posix = path.as_posix()
            if any(skip in posix for skip in SKIP_PARTS):
                continue
            for lineno, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if "linnex.ru" in line:
                    hits.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()[:100]}")
    if hits:
        print("prod_host_canon: linnex.ru в исходниках — платформа только linnex.io:")
        for hit in hits[:10]:
            print(f"  {hit}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
