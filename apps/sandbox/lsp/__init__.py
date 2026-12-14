"""Языковые серверы редактора."""

from typing import assert_never

from apps.sandbox.lsp.csharp import csharp_lsp_command, prepare_csharp_lsp_workspace
from apps.sandbox.lsp.go import go_lsp_command
from apps.sandbox.lsp.node import node_lsp_command, prepare_node_lsp_workspace
from apps.sandbox.lsp.python import prepare_python_lsp_workspace, python_lsp_command
from core.capabilities import CapabilityLanguage
from core.capabilities.lsp_session import LspTools


def language_server(language: CapabilityLanguage) -> LspTools:
    match language:
        case "python":
            return LspTools(python_lsp_command, prepare_python_lsp_workspace)
        case "javascript" | "typescript":
            return LspTools(node_lsp_command, prepare_node_lsp_workspace)
        case "go":
            return LspTools(go_lsp_command, env={"GOPROXY": "off", "GO111MODULE": "on"})
        case "csharp":
            return LspTools(csharp_lsp_command, prepare_csharp_lsp_workspace)
    assert_never(language)
