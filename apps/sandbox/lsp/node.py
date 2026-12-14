"""Node language server command and vfs prepare."""

from __future__ import annotations

from pathlib import Path

from apps.sandbox.services.libraries import ensure_node_lsp_modules, ensure_node_sandbox_modules
from core.capabilities.models import LspWorkspace
from core.capabilities.runtime_executables import (
    resolve_runtime_executable,
    runtime_executable_required_message,
)


def node_lsp_command() -> list[str]:
    cache = ensure_node_lsp_modules()
    binary = cache / "node_modules" / ".bin" / "typescript-language-server"
    if resolve_runtime_executable("node") is None:
        raise RuntimeError(runtime_executable_required_message("node"))
    if not binary.is_file():
        raise RuntimeError(
            "typescript-language-server is required for javascript/typescript code_node LSP"
        )
    return [str(binary), "--stdio"]


def prepare_node_lsp_workspace(root: Path, workspace: LspWorkspace) -> None:
    _ = workspace
    sandbox = ensure_node_sandbox_modules()
    link = root / "node_modules"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(sandbox / "node_modules", target_is_directory=True)
