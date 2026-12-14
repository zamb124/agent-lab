"""Собирает каталог автономных SDK из локальных Linux-пакетов и окружений узла."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.dev.sandbox_environment import assemble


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
        _ = shutil.copyfile(Path("apps/sandbox/sdk/linnex.py"), packages / "linnex.py")
        assemble(base / "python", packages, release / "python")
        assemble(base / "javascript", modules.parent, release / "javascript")
        for name in ("typescript", "node"):
            (release / name).symlink_to("javascript", target_is_directory=True)
        for folder in base.iterdir():
            if folder.is_dir() and not (release / folder.name).exists():
                _ = shutil.copytree(folder, release / folder.name, symlinks=True)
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
