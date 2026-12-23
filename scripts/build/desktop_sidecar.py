"""Сайдкар IDE-агента `linnex-agent` для окна Linnex Agent.

Tauri берёт `bundle.externalBin` (`binaries/linnex-agent-<target triple>`) уже на компиляции
`src-tauri`, поэтому сайдкар собирается до `cargo clippy`, `cargo test` и `tauri build`.
Запуск: `uv run python -m scripts.build.desktop_sidecar [--target <triple>] [--release]`.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path
from typing import Protocol, cast

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
TAURI_CONF = DESKTOP / "src-tauri" / "tauri.conf.json"
BINARIES = TAURI_CONF.parent / "binaries"
PACKAGE = "linnex-agent"
UNIVERSAL_MACOS = "universal-apple-darwin"
MACOS_SLICES = ("aarch64-apple-darwin", "x86_64-apple-darwin")


def macos_deployment_target() -> str:
    """Match Tauri's deployment target across Cargo, the window and the signed updater."""
    from core.types import parse_json_object, require_json_object

    config = parse_json_object(TAURI_CONF.read_bytes(), TAURI_CONF.name)
    bundle = require_json_object(config["bundle"], "bundle")
    macos = require_json_object(bundle["macOS"], "bundle.macOS")
    version = macos["minimumSystemVersion"]
    if not isinstance(version, str) or not version.strip():
        raise ValueError(f"{TAURI_CONF}: expected bundle.macOS.minimumSystemVersion")
    return version


def host_triple() -> str:
    rustc = subprocess.run(
        ["rustc", "-vV"], cwd=DESKTOP, check=True, capture_output=True, text=True
    )
    for line in rustc.stdout.splitlines():
        if line.startswith("host: "):
            return line.removeprefix("host: ")
    raise RuntimeError("rustc -vV: host triple is missing")


def exe_suffix(triple: str) -> str:
    return ".exe" if "windows" in triple else ""


def build(triple: str | None, profile: str, *, driver: bool = False) -> Path:
    """Без `triple` — сборка под хост в общий `target/<profile>`, который делят clippy и тесты."""
    args = ["cargo", "build", "--locked", "-p", PACKAGE]
    if driver:
        args += ["--bin", PACKAGE, "-p", "linnex-core", "--example", "core_stdio"]
    if profile == "release":
        args.append("--release")
    if triple is not None:
        args += ["--target", triple]
    _ = subprocess.run(args, cwd=DESKTOP, check=True)
    target_dir = DESKTOP / "target" if triple is None else DESKTOP / "target" / triple
    return target_dir / profile / f"{PACKAGE}{exe_suffix(triple or host_triple())}"


class _Args(Protocol):
    target: str | None
    release: bool


def prepare(target: str | None, profile: str, *, driver: bool = False) -> Path:
    """Собрать агент и подготовить externalBin Tauri для выбранной платформы."""
    triple = target or host_triple()
    _ = BINARIES.mkdir(parents=True, exist_ok=True)
    destination = BINARIES / f"{PACKAGE}-{triple}{exe_suffix(triple)}"
    if triple == UNIVERSAL_MACOS:
        # Tauri universal build компилирует каждый slice отдельно и externalBin
        # резолвит уже per-arch имя. Поэтому рядом с universal binary раскладываем
        # и исходные архитектурные сайдкары, а не только результат lipo.
        slices: list[str] = []
        for arch in MACOS_SLICES:
            built = build(arch, profile)
            arch_destination = BINARIES / f"{PACKAGE}-{arch}{exe_suffix(arch)}"
            _ = shutil.copy2(built, arch_destination)
            slices.append(str(arch_destination))
        _ = subprocess.run(["lipo", "-create", "-output", str(destination), *slices], check=True)
    else:
        _ = shutil.copy2(build(target, profile, driver=driver), destination)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--target", help=f"target triple; {UNIVERSAL_MACOS} — lipo двух архитектур macOS"
    )
    _ = parser.add_argument("--release", action="store_true")
    args = cast(_Args, cast(object, parser.parse_args()))
    profile = "release" if args.release else "debug"
    print(prepare(args.target, profile).relative_to(ROOT))


if __name__ == "__main__":
    main()
