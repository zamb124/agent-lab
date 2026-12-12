"""WebDriver-автоматизация окна не проникает в production-сборку Linnex Desktop.

Порт 4445 открывает `tauri-plugin-wdio-webdriver`; инварианты изоляции:
плагин optional и включён только в opt-in фичу `e2e`, `default` фичи его не несут,
capabilities не ссылаются на permission плагина (иначе non-e2e сборка падает),
регистрация в `lib.rs` — только под `#[cfg(feature = "e2e")]`.
"""

from __future__ import annotations

import json
import re
import sys
from typing import cast

from scripts.gates.kit import REPO_ROOT, report

DESKTOP = REPO_ROOT / "desktop"
CARGO_TOML = DESKTOP / "src-tauri" / "Cargo.toml"
LIB_RS = DESKTOP / "src-tauri" / "src" / "lib.rs"
CAPABILITIES = DESKTOP / "src-tauri" / "capabilities"


def main() -> int:
    errors: list[str] = []
    cargo = CARGO_TOML.read_text(encoding="utf-8")

    dependency = re.search(
        r"^tauri-plugin-wdio-webdriver\s*=\s*\{(?P<body>[^}]+)\}", cargo, re.MULTILINE
    )
    if dependency is None:
        errors.append("desktop/src-tauri/Cargo.toml: нет зависимости tauri-plugin-wdio-webdriver")
    elif "optional = true" not in dependency.group("body"):
        errors.append(
            "desktop/src-tauri/Cargo.toml: tauri-plugin-wdio-webdriver обязан быть optional = true"
        )

    default_features = re.search(r"^default\s*=\s*\[(?P<body>[^\]]*)\]", cargo, re.MULTILINE)
    if default_features is not None and "e2e" in default_features.group("body"):
        errors.append(
            "desktop/src-tauri/Cargo.toml: фича e2e не должна входить в default — production-сборка обязана оставаться без WebDriver-порта"
        )

    e2e_feature = re.search(r"^e2e\s*=\s*\[(?P<body>[^\]]*)\]", cargo, re.MULTILINE)
    if e2e_feature is None or "dep:tauri-plugin-wdio-webdriver" not in e2e_feature.group("body"):
        errors.append(
            "desktop/src-tauri/Cargo.toml: фича e2e обязана подключать dep:tauri-plugin-wdio-webdriver"
        )

    lib_rs = LIB_RS.read_text(encoding="utf-8")
    registration = re.search(
        r"(?P<cfg>#\[cfg\(feature = \"e2e\"\)]\s*\n\s*)?let builder = builder\.plugin\(tauri_plugin_wdio_webdriver::init\(\)\);",
        lib_rs,
    )
    if registration is None:
        errors.append("desktop/src-tauri/src/lib.rs: нет регистрации tauri_plugin_wdio_webdriver")
    elif registration.group("cfg") is None:
        errors.append(
            "desktop/src-tauri/src/lib.rs: регистрация wdio-webdriver обязана быть под #[cfg(feature = \"e2e\")]"
        )

    for capability in sorted(CAPABILITIES.glob("*.json")):
        payload = cast(dict[str, object], json.loads(capability.read_text(encoding="utf-8")))
        permissions = cast(list[object], payload.get("permissions", []))
        wdio = [name for name in (str(permission) for permission in permissions) if "wdio" in name]
        if wdio:
            errors.append(
                f"{capability.relative_to(REPO_ROOT)}: permission {wdio[0]} ломает non-e2e сборку — автоматизация идёт по HTTP-порту плагина, IPC permission не нужен"
            )

    return report("desktop.webdriver_isolation", errors)


if __name__ == "__main__":
    sys.exit(main())
