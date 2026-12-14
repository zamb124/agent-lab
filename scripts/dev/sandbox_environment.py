"""Собирает автономный комплект окружения из OCI и каталога установленных зависимостей."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from core.sandbox.build import BuildEnvironment
from core.sandbox.program import ProgramStore


def assemble(base: Path, packages: Path, destination: Path) -> None:
    env = BuildEnvironment.model_validate_json((base / "environment.json").read_bytes())
    source = packages.resolve(strict=True)
    files: dict[str, bytes] = {}
    executable: set[str] = set()
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"package must contain regular files: {path}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f"unsupported package entry: {path}")
        name = path.relative_to(source).as_posix()
        files[name] = path.read_bytes()
        if os.access(path, os.X_OK):
            executable.add(name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as workspace:
        staging = Path(workspace)
        release = staging / "release"
        release.mkdir()
        store = ProgramStore(staging, company_id="environment", max_bytes=1 << 30)
        shim = f"task-{env.architecture}"
        _ = (release / shim).write_bytes((base / shim).read_bytes())
        runtime = env.runtime.digest
        _ = store.publish(base / "runtime.tar", digest=runtime, architecture=env.architecture)
        digest = store.compose(
            base_digest=runtime, architecture=env.architecture, files=files,
            executables=frozenset(executable), argv=[f"/src/{shim}"],
        )
        store.export(digest, release / "runtime.tar", architecture=env.architecture)
        env.runtime.digest = digest
        if env.builder is not None:
            if env.builder.digest == runtime:
                env.builder.digest = digest
            else:
                _ = store.publish(base / "builder.tar", digest=env.builder.digest, architecture=env.architecture)
                store.export(env.builder.digest, release / "builder.tar", architecture=env.architecture)
        _ = (release / "environment.json").write_text(env.model_dump_json(), encoding="utf-8")
        _ = release.rename(destination)


class _Args(argparse.Namespace):
    base: Path = Path()
    packages: Path = Path()
    destination: Path = Path()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "packages", "destination"):
        _ = parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args(namespace=_Args())
    assemble(args.base, args.packages, args.destination)


if __name__ == "__main__":
    main()
