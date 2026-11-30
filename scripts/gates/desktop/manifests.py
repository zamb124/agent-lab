"""Один источник фактов Linnex Agent в манифестах `desktop/`.

Версия — только `[workspace.package]` корня; крейты наследуют версию, edition и lints, общие
зависимости берут `workspace = true`; `tauri.conf.json` без `version`; тулчейн закреплён
версией; `Cargo.lock` один; имя сайдкара одинаково в `bundle.externalBin`, пакете
`linnex-agent`, окне (`lifecycle.rs`) и сборщике (`scripts/build/desktop_sidecar.py`).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from scripts.build import desktop_sidecar
from scripts.gates.kit import REPO_ROOT, report

DESKTOP = REPO_ROOT / "desktop"
TAURI_CONF = DESKTOP / "src-tauri" / "tauri.conf.json"
LIFECYCLE = DESKTOP / "src-tauri" / "src" / "lifecycle.rs"
INHERITED_KEYS = ("version", "edition")
DEPENDENCY_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")
PINNED_CHANNEL = re.compile(r"^\d+\.\d+\.\d+$")
HEADER = re.compile(r"^\[([A-Za-z0-9_.-]+)]$")
DEP_KEY = re.compile(r"^([A-Za-z0-9_-]+)")
MEMBERS = re.compile(r"members\s*=\s*\[(.*?)\]", re.DOTALL)


def _sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {"": []}
    current = ""
    for line in text.splitlines():
        header = HEADER.fullmatch(line.strip())
        if header is None:
            sections[current].append(line)
            continue
        current = header.group(1)
        sections[current] = []
    return {name: "\n".join(lines) for name, lines in sections.items()}


def _inherits(section: str, key: str) -> bool:
    dotted = rf"^{re.escape(key)}\.workspace\s*=\s*true\s*$"
    inline = rf"^{re.escape(key)}\s*=\s*\{{\s*workspace\s*=\s*true\s*\}}\s*$"
    return (
        re.search(dotted, section, re.MULTILINE) is not None
        or re.search(inline, section, re.MULTILINE) is not None
    )


def _dep_names(section: str) -> list[str]:
    names: list[str] = []
    for line in section.splitlines():
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            continue
        match = DEP_KEY.match(stripped)
        if match is not None:
            names.append(match.group(1))
    return names


def _member_errors(manifest_path: Path, shared: set[str]) -> list[str]:
    rel = manifest_path.relative_to(REPO_ROOT)
    sections = _sections(manifest_path.read_text(encoding="utf-8"))
    package = sections.get("package", "")
    errors = [
        f"{rel}: [package] {key} — только `{key}.workspace = true`"
        for key in INHERITED_KEYS
        if not _inherits(package, key)
    ]
    if re.search(r"^workspace\s*=\s*true\s*$", sections.get("lints", ""), re.MULTILINE) is None:
        errors.append(f"{rel}: [lints] — только `workspace = true`")
    for table in DEPENDENCY_TABLES:
        section = sections.get(table, "")
        errors.extend(
            f"{rel}: [{table}] {name} есть в [workspace.dependencies] — `workspace = true`"
            for name in _dep_names(section)
            if name in shared and not _inherits(section, name)
        )
    return errors


def _members(workspace: str) -> list[str]:
    found = MEMBERS.search(workspace)
    if found is None:
        raise SystemExit("desktop.manifests: [workspace] members is missing")
    return re.findall(r'"([^"]+)"', found.group(1))


def main() -> int:
    errors: list[str] = []
    root = _sections((DESKTOP / "Cargo.toml").read_text(encoding="utf-8"))
    workspace = root.get("workspace", "")
    package = root.get("workspace.package", "")
    if re.search(r'^version\s*=\s*"', package, re.MULTILINE) is None:
        errors.append(
            "desktop/Cargo.toml: [workspace.package] version — единственный источник версии"
        )
    shared = set(_dep_names(root.get("workspace.dependencies", "")))
    for member in _members(workspace):
        errors += _member_errors(DESKTOP / member / "Cargo.toml", shared)

    channel = _sections((DESKTOP / "rust-toolchain.toml").read_text(encoding="utf-8")).get(
        "toolchain", ""
    )
    pinned = re.search(r'^channel\s*=\s*"([^"]+)"', channel, re.MULTILINE)
    if pinned is None or PINNED_CHANNEL.fullmatch(pinned.group(1)) is None:
        errors.append("desktop/rust-toolchain.toml: channel — точная версия `X.Y.Z`")

    conf = TAURI_CONF.read_text(encoding="utf-8")
    if re.search(r'"version"\s*:', conf) is not None:
        errors.append(
            "desktop/src-tauri/tauri.conf.json: `version` — версия только в desktop/Cargo.toml"
        )
    sidecar = desktop_sidecar.PACKAGE
    if f'"externalBin": ["binaries/{sidecar}"]' not in conf:
        errors.append(f'tauri.conf.json: bundle.externalBin — ["binaries/{sidecar}"]')
    agent_package = _sections(
        (DESKTOP / "crates" / sidecar / "Cargo.toml").read_text(encoding="utf-8")
    ).get("package", "")
    if f'name = "{sidecar}"' not in agent_package:
        errors.append(f"desktop/crates/{sidecar}/Cargo.toml: package.name — {sidecar}")
    if f'IDE_AGENT_BINARY: &str = "{sidecar}";' not in LIFECYCLE.read_text(encoding="utf-8"):
        errors.append(f'desktop/src-tauri/src/lifecycle.rs: IDE_AGENT_BINARY — "{sidecar}"')

    locks = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in DESKTOP.rglob("Cargo.lock")
        if "target" not in path.parts
    )
    if locks != ["desktop/Cargo.lock"]:
        errors.append(f"Cargo.lock только desktop/Cargo.lock, найдено: {locks}")
    return report("desktop.manifests", errors)


if __name__ == "__main__":
    sys.exit(main())
