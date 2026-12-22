"""Каталоги кэша code runner читаются из Settings."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from core.capabilities.runner_cache import (
    ensure_sandbox_cache,
    node_sandbox_modules_root,
    python_sandbox_site_root,
    sandbox_exec_repo_root,
    sandbox_lsp_cache_root,
)
from core.config import get_settings
from core.config.base import BaseSettings


def test_sandbox_exec_lsp_cache_reads_nested_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SANDBOX_EXEC__LSP_CACHE", "/tmp/platform-lsp-cache")
    assert BaseSettings().sandbox_exec.lsp_cache == "/tmp/platform-lsp-cache"


def test_lsp_cache_root_default_is_repo_cache() -> None:
    settings = get_settings().sandbox_exec
    previous = settings.lsp_cache
    settings.lsp_cache = "  "
    try:
        assert sandbox_lsp_cache_root() == sandbox_exec_repo_root() / ".sandbox-cache"
    finally:
        settings.lsp_cache = previous


def test_python_sandbox_site_survives_docs_clean() -> None:
    assert python_sandbox_site_root() == (
        sandbox_exec_repo_root() / ".sandbox-cache" / "sandbox-python-site"
    )


def test_python_sandbox_site_uses_configured_dir() -> None:
    settings = get_settings().sandbox_exec
    previous = settings.python_sandbox_site
    settings.python_sandbox_site = "/tmp/python-sandbox-site"
    try:
        assert python_sandbox_site_root().as_posix() == "/tmp/python-sandbox-site"
    finally:
        settings.python_sandbox_site = previous


def test_node_sandbox_modules_default_suffix() -> None:
    settings = get_settings().sandbox_exec
    previous = settings.node_sandbox_modules
    settings.node_sandbox_modules = ""
    try:
        assert node_sandbox_modules_root() == (
            sandbox_exec_repo_root() / ".sandbox-cache" / "sandbox-node-modules"
        )
    finally:
        settings.node_sandbox_modules = previous


def test_cache_installers_share_a_writer_only_for_the_same_tool(tmp_path: Path) -> None:
    parallel = Barrier(2, timeout=5)

    def ensure(tool: str) -> None:
        cache = tmp_path / tool
        marker = cache / "ready"

        def install() -> None:
            cache.mkdir()
            _ = parallel.wait()
            marker.touch(exist_ok=False)

        ensure_sandbox_cache(cache, marker.is_file, install)
        assert marker.is_file()

    with ThreadPoolExecutor(max_workers=4) as pool:
        _ = list(pool.map(ensure, ("node", "python", "node", "python")))


def test_incomplete_install_releases_the_cache_for_repair(tmp_path: Path) -> None:
    cache = tmp_path / "editor"
    marker = cache / "ready"
    with pytest.raises(RuntimeError, match="incomplete"):
        ensure_sandbox_cache(cache, marker.is_file, cache.mkdir)
    ensure_sandbox_cache(cache, marker.is_file, marker.touch)
    assert marker.is_file()
