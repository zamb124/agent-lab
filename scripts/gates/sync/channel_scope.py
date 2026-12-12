"""Ratchet-гейт: прямой доступ к строкам SyncChannel вне require_channel_scope не растёт.

Канон sync.mdc: объектный доступ к каналу — только через
`services/channel_scope.py::require_channel_scope` (FGA check до existence).
Прямой `SyncChannel.get/by_channel_id` в services/realtime допустим только как
загрузка данных ПОСЛЕ установленного доступа; счётчик на файл не растёт.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

_ROOTS: tuple[str, ...] = ("apps/sync/services", "apps/sync/realtime")
# scope-хелпер — единственное место, где прямой доступ является механизмом;
# access service — слой FGA-грантов; read helpers — сборка read-модели после доступа.
_EXEMPT: frozenset[str] = frozenset(
    {
        "apps/sync/services/channel_scope.py",
        "apps/sync/services/sync_channel_access_service.py",
        "apps/sync/channel_read_helpers.py",
    }
)

_PATTERN = re.compile(r"\bSyncChannel\.(?:get|require_channel|by_channel_id)\(")

# Baseline: текущие счётчики на файл. Снижать — можно и нужно; расти — нельзя.
_BASELINE: dict[str, int] = {
    "apps/sync/services/call_service.py": 3,
    "apps/sync/services/call_link_service.py": 4,
    "apps/sync/services/message_service.py": 8,
    "apps/sync/services/recording_service.py": 1,
    "apps/sync/realtime/call_handlers.py": 2,
    "apps/sync/realtime/handlers.py": 1,
    "apps/sync/realtime/speech_to_chat_workflow.py": 2,
}


def _iter_files() -> list[Path]:
    files: list[Path] = []
    for root in _ROOTS:
        base = REPO_ROOT / root
        if base.is_dir():
            files.extend(sorted(base.rglob("*.py")))
    return files


def main() -> int:
    failures: list[str] = []
    reductions: list[str] = []
    seen: dict[str, int] = {}
    for path in _iter_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in _EXEMPT or "__pycache__" in rel:
            continue
        text = path.read_text(encoding="utf-8")
        count = len(_PATTERN.findall(text))
        if count == 0:
            continue
        seen[rel] = count
        baseline = _BASELINE.get(rel, 0)
        if count > baseline:
            failures.append(
                f"{rel}: direct SyncChannel loads {count} > baseline {baseline} — "
                "object access goes through require_channel_scope (sync.mdc)"
            )
        elif count < baseline:
            reductions.append(f"{rel}: {baseline} -> {count} (update baseline)")
    for rel, baseline in _BASELINE.items():
        if rel not in seen and baseline > 0:
            reductions.append(f"{rel}: {baseline} -> 0 (update baseline)")
    if reductions:
        for line in reductions:
            print(f"reduce: {line}")
    if failures:
        report("sync.channel_scope", failures)
        return 1
    print("check_sync_channel_scope OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
