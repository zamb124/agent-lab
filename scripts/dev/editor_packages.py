"""Пакеты SDK и языковых серверов."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from pathlib import Path
from threading import Lock
from time import monotonic

from core.capabilities.lsp_commands import python_lsp_interpreter
from core.capabilities.runner_cache import (
    ensure_sandbox_cache,
    node_sandbox_modules_root,
    python_sandbox_site_root,
    sandbox_lsp_cache_root,
)
from core.capabilities.runtime_executables import (
    editor_runtime_env,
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

    def publish() -> None:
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

    ensure_sandbox_cache(cache, ready, publish)
    return cache


def _install(build: Path, command: list[str]) -> None:
    # Staging directories are disposable. Keep verified package downloads across rebuilds.
    downloads = sandbox_lsp_cache_root() / ".cache"
    env = sandbox_process_env(
        build.parent,
        {"UV_CACHE_DIR": str(downloads / "uv"), "npm_config_cache": str(downloads / "npm")},
    )
    env.update(editor_runtime_env())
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
        go_bin = resolve_runtime_executable("go")
        if go_bin is None:
            raise RuntimeError(runtime_executable_required_message("go"))
        gobin.mkdir(parents=True, exist_ok=True)
        env = sandbox_process_env(cache)
        env.update(editor_runtime_env())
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

    ensure_sandbox_cache(cache, ready, install)
    return binary


def ensure_csharp_lsp() -> Path:
    cache = sandbox_lsp_cache_root() / "sandbox-csharp-lsp"
    binary = cache / "csharp-ls"

    def ready() -> bool:
        return binary.is_file()

    def install() -> None:
        dotnet = resolve_runtime_executable("dotnet")
        if dotnet is None:
            raise RuntimeError(runtime_executable_required_message("dotnet"))
        cache.mkdir(parents=True, exist_ok=True)
        env = sandbox_process_env(cache, editor_runtime_env())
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

    ensure_sandbox_cache(cache, ready, install)
    return binary


def ensure_editor_packages() -> None:
    """Prepare each independent cache once, reporting wall time even if a sibling stalls."""
    installers = (
        ensure_python_sandbox_site,
        ensure_node_sandbox_modules,
        ensure_node_lsp_modules,
        python_lsp_interpreter,
        ensure_go_lsp,
        ensure_csharp_lsp,
    )
    output = Lock()

    def prepare(install: Callable[[], Path]) -> None:
        started = monotonic()
        with output:
            print(f"editor: {install.__name__} started", flush=True)
        _ = install()
        with output:
            print(f"editor: {install.__name__} ready in {monotonic() - started:.2f}s", flush=True)

    with ThreadPoolExecutor(max_workers=len(installers), thread_name_prefix="editor") as pool:
        pending = [pool.submit(copy_context().run, prepare, install) for install in installers]
        for future in as_completed(pending):
            future.result()
