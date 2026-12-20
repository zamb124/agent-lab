"""Пакеты SDK и языковых серверов."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from core.capabilities.lsp_commands import python_lsp_interpreter, run_exclusive_lsp_install
from core.capabilities.runner_cache import (
    node_sandbox_modules_root,
    python_sandbox_site_root,
    sandbox_cache_lock,
    sandbox_lsp_cache_root,
)
from core.capabilities.runtime_executables import (
    platform_runtime_bin_dir,
    resolve_runtime_executable,
    runtime_executable_required_message,
)
from core.types import parse_json_object, require_json_object
from core.utils.process_env import sandbox_process_env

_ROOT = Path(__file__).resolve().parents[2] / "apps/sandbox"
_SDK = _ROOT / "sdk"
_SANDBOX_REQUIREMENTS = _SDK / "requirements.txt"
_REQUIRED_SENTINEL_PACKAGES = (
    "pandas",
    "openpyxl",
    "pydantic",
    "jinja2",
    "rapidfuzz",
    "lxml",
    "PIL",
    "pypdf",
    "jwt",
    "cryptography",
    "phonenumbers",
    "docx",
    "pptx",
    "reportlab",
    "jsonschema",
    "markdown",
    "croniter",
    "segno",
)


def _prepare(
    cache: Path,
    marker: str,
    digest: str,
    complete: Callable[[Path], bool],
    install: Callable[[Path], None],
) -> Path:
    def ready() -> bool:
        stamp = cache / marker
        return (
            stamp.is_file()
            and stamp.read_text(encoding="utf-8").strip() == digest
            and complete(cache)
        )

    if ready():
        return cache
    with sandbox_cache_lock(cache):
        if ready():
            return cache
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache.parent) as tmpdir:
            build = Path(tmpdir) / "packages"
            build.mkdir()
            install(build)
            if not complete(build):
                raise RuntimeError(f"Incomplete package installation for {cache.name}")
            _ = (build / marker).write_text(digest, encoding="utf-8")
            previous = Path(tmpdir) / "previous"
            if cache.exists():
                _ = cache.rename(previous)
            try:
                _ = build.rename(cache)
            except OSError:
                if previous.exists():
                    _ = previous.rename(cache)
                raise
    return cache


def _install(build: Path, command: list[str]) -> None:
    env = sandbox_process_env(build.parent)
    env["PATH"] = f"{platform_runtime_bin_dir()}{os.pathsep}{env.get('PATH', '')}"
    completed = subprocess.run(
        command,
        cwd=build,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode:
        raise RuntimeError(f"{command[0]} failed: {completed.stderr}")


def ensure_python_sandbox_site() -> Path:
    digest = hashlib.sha256(_SANDBOX_REQUIREMENTS.read_bytes()).hexdigest()

    def complete(root: Path) -> bool:
        return all((root / pkg).exists() for pkg in _REQUIRED_SENTINEL_PACKAGES)

    def install(build: Path) -> None:
        uv = shutil.which("uv")
        if uv is None:
            raise RuntimeError("uv is required to install python sandbox site-packages")
        _install(
            build,
            [
                uv,
                "pip",
                "install",
                "--python",
                sys.executable,
                "--target",
                str(build),
                "-r",
                str(_SANDBOX_REQUIREMENTS),
            ],
        )

    return _prepare(python_sandbox_site_root(), ".requirements.sha256", digest, complete, install)


def _node_modules(source: Path, cache: Path) -> Path:
    package = (source / "package.json").read_bytes()
    lock = (source / "package-lock.json").read_bytes()
    digest = hashlib.sha256(package + lock).hexdigest()
    dependencies = require_json_object(
        parse_json_object(package, "package.json")["dependencies"], "dependencies"
    )

    def complete(root: Path) -> bool:
        return all(
            (root / "node_modules" / name / "package.json").is_file() for name in dependencies
        )

    def install(build: Path) -> None:
        npm = resolve_runtime_executable("npm")
        if npm is None:
            raise RuntimeError(runtime_executable_required_message("npm"))
        _ = (build / "package.json").write_bytes(package)
        _ = (build / "package-lock.json").write_bytes(lock)
        _install(build, [npm, "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"])

    return _prepare(cache, ".package.sha256", digest, complete, install)


def ensure_node_sandbox_modules() -> Path:
    return _node_modules(_SDK, node_sandbox_modules_root())


def ensure_node_lsp_modules() -> Path:
    return _node_modules(_ROOT / "lsp", sandbox_lsp_cache_root() / "sandbox-node-lsp-modules")


def ensure_go_lsp() -> Path:
    cache = sandbox_lsp_cache_root() / "sandbox-go-lsp"
    gobin = cache / "bin"
    binary = gobin / "gopls"

    def ready() -> bool:
        return binary.is_file()

    def install() -> None:
        if ready():
            return
        go_bin = resolve_runtime_executable("go")
        if go_bin is None:
            raise RuntimeError(runtime_executable_required_message("go"))
        gobin.mkdir(parents=True, exist_ok=True)
        env = sandbox_process_env(cache)
        env["PATH"] = f"{platform_runtime_bin_dir()}{os.pathsep}{env.get('PATH', '')}"
        env["GOBIN"] = str(gobin)
        completed = subprocess.run(
            [go_bin, "install", "golang.org/x/tools/gopls@v0.24.0"],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        if ready():
            return
        raise RuntimeError(f"gopls install failed: {completed.stderr}")

    run_exclusive_lsp_install(
        ready=ready,
        install=install,
        lock_dir=cache.parent / f".{cache.name}.install-lock",
    )
    if not binary.is_file():
        raise RuntimeError("gopls is required for go code_node LSP")
    return binary


def ensure_csharp_lsp() -> Path:
    cache = sandbox_lsp_cache_root() / "sandbox-csharp-lsp"
    binary = cache / "csharp-ls"

    def ready() -> bool:
        return binary.is_file()

    def install() -> None:
        if ready():
            return
        dotnet = resolve_runtime_executable("dotnet")
        if dotnet is None:
            raise RuntimeError(runtime_executable_required_message("dotnet"))
        cache.mkdir(parents=True, exist_ok=True)
        env = _dotnet_env(dotnet, cache)
        completed = subprocess.run(
            [
                dotnet,
                "tool",
                "install",
                "csharp-ls",
                "--version",
                "0.28.0",
                "--tool-path",
                str(cache),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        if ready():
            return
        raise RuntimeError(f"csharp-ls install failed: {completed.stderr}")

    run_exclusive_lsp_install(
        ready=ready,
        install=install,
        lock_dir=cache.parent / f".{cache.name}.install-lock",
    )
    if not binary.is_file():
        raise RuntimeError("csharp-ls is required for csharp code_node LSP")
    return binary


def _dotnet_env(dotnet: str, home: Path) -> dict[str, str]:
    env = sandbox_process_env(home)
    env["PATH"] = f"{platform_runtime_bin_dir()}{os.pathsep}{env.get('PATH', '')}"
    env["DOTNET_ROOT"] = str(Path(dotnet).resolve().parent)
    return env

def ensure_editor_packages() -> None:
    for install in (
        ensure_python_sandbox_site, ensure_node_sandbox_modules, ensure_node_lsp_modules,
        python_lsp_interpreter, ensure_go_lsp, ensure_csharp_lsp,
    ):
        _ = install()
