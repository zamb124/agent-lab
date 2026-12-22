"""Собирает каталог автономных SDK из локальных Linux-пакетов и окружений узла."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from core.capabilities.runtime_executables import resolve_runtime_executable
from scripts.dev.sandbox_cargo import sandbox_binary

ALIASES = {"typescript": "javascript", "node": "javascript", "dotnet": "csharp", "php": "php-semver"}


def csharp_launcher(staging: Path) -> Path:
    """Compile only trusted launcher sources once per SDK release, without a package feed."""
    dotnet = resolve_runtime_executable("dotnet")
    if dotnet is None:
        raise RuntimeError("The .NET 10 SDK is required to package the C# launcher")
    output = staging / "csharp"
    _ = subprocess.run(
        [
            dotnet, "build", "apps/sandbox/sdk/launcher.csproj", "--configuration", "Release",
            "--artifacts-path", staging / "artifacts", "--output", output,
        ],
        check=True,
    )
    if {p.name for p in output.iterdir()} != {"launcher.dll", "launcher.runtimeconfig.json"}:
        raise RuntimeError("Unexpected C# launcher contents")
    return output


def build(kit: Path, *, python: Path, node_modules: Path, destination: Path) -> None:
    base = kit.resolve(strict=True) / "environments"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as workspace:
        staging = Path(workspace)
        release = staging / "sdk"
        release.mkdir()
        modules = staging / "javascript" / "node_modules"
        _ = shutil.copytree(
            node_modules, modules, symlinks=True, ignore=shutil.ignore_patterns(".bin", ".package-lock.json"),
        )
        packages = staging / "python"
        _ = shutil.copytree(python, packages, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        _ = shutil.copyfile(Path("sdk/sandbox/linnex.py"), packages / "linnex.py")
        binary = sandbox_binary()
        for language, source in (
            ("python", packages), ("javascript", modules.parent), ("csharp", csharp_launcher(staging)),
        ):
            _ = subprocess.run(
                [binary, "bundle", base / language, source, release / language], check=True,
            )
        for folder in base.iterdir():
            if folder.name not in ALIASES and folder.is_dir() and not (release / folder.name).exists():
                _ = shutil.copytree(folder, release / folder.name, symlinks=True)
        for name, target in ALIASES.items():
            if (release / target).is_dir():
                (release / name).symlink_to(target, target_is_directory=True)
        _ = release.rename(destination)


class _Args(argparse.Namespace):
    kit: Path = Path()
    python: Path = Path()
    node_modules: Path = Path()
    destination: Path = Path()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("kit", "python", "node-modules", "destination"):
        _ = parser.add_argument(f"--{flag}", type=Path, required=True)
    args = parser.parse_args(namespace=_Args())
    build(args.kit, python=args.python, node_modules=args.node_modules, destination=args.destination)


if __name__ == "__main__":
    main()
