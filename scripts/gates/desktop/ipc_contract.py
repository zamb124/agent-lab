"""IPC окна Linnex Agent: команды и события Rust совпадают с мостом окна и моком e2e.

Команды — `tauri::generate_handler!` (`desktop/src-tauri/src/lib.rs`) и `#[tauri::command]`
в `commands.rs`; события — константы `*_EVENT` (`desktop://*`) в `desktop/src-tauri/src`.
Мост `tauri-desktop-bridge.ts` вызывает ровно эти команды и слушает ровно эти события;
мок `window.__TAURI__` в `tests/ui/desktop/harness.py` реализует ровно эти команды.
"""

from __future__ import annotations

import re
import sys

from scripts.gates.kit import REPO_ROOT, report

TAURI_SRC = REPO_ROOT / "desktop" / "src-tauri" / "src"
BRIDGE = REPO_ROOT / "core" / "frontend" / "static" / "lib" / "utils" / "tauri-desktop-bridge.ts"
HARNESS = REPO_ROOT / "tests" / "ui" / "desktop" / "harness.py"

HANDLER = re.compile(r"generate_handler!\[(?P<body>[^\]]*)\]")
COMMAND_FN = re.compile(r"#\[tauri::command\]\s*pub (?:async )?fn (\w+)")
EVENT_CONST = re.compile(r'(?:pub )?const \w+_EVENT: &str = "(desktop://[\w-]+)";')
BRIDGE_INVOKE = re.compile(r"invoke<[^>]*>\('(\w+)'")
BRIDGE_LISTEN = re.compile(r"listen<[^>]*>\('(desktop://[\w-]+)'")
HARNESS_CASE = re.compile(r"case '(\w+)':")


def _diff(label: str, expected: set[str], actual: set[str]) -> list[str]:
    errors = [f"{label}: нет {name}" for name in sorted(expected - actual)]
    errors += [f"{label}: лишняя {name}" for name in sorted(actual - expected)]
    return errors


def main() -> int:
    lib = (TAURI_SRC / "lib.rs").read_text(encoding="utf-8")
    handler = HANDLER.search(lib)
    if handler is None:
        return report(
            "desktop.ipc_contract", ["desktop/src-tauri/src/lib.rs: generate_handler! не найден"]
        )
    registered = {
        item.strip().removeprefix("commands::")
        for item in handler.group("body").split(",")
        if item.strip()
    }
    declared = set(COMMAND_FN.findall((TAURI_SRC / "commands.rs").read_text(encoding="utf-8")))
    events = {
        event
        for path in sorted(TAURI_SRC.glob("*.rs"))
        for event in EVENT_CONST.findall(path.read_text(encoding="utf-8"))
    }
    bridge = BRIDGE.read_text(encoding="utf-8")
    errors = _diff("commands.rs ↔ generate_handler!", registered, declared)
    errors += _diff(
        "tauri-desktop-bridge.ts команды", registered, set(BRIDGE_INVOKE.findall(bridge))
    )
    errors += _diff("tauri-desktop-bridge.ts события", events, set(BRIDGE_LISTEN.findall(bridge)))
    errors += _diff(
        "tests/ui/desktop/harness.py мок",
        registered,
        set(HARNESS_CASE.findall(HARNESS.read_text(encoding="utf-8"))),
    )
    return report("desktop.ipc_contract", errors)


if __name__ == "__main__":
    sys.exit(main())
