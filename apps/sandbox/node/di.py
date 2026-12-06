"""DI workload node: sandbox JavaScript и TypeScript."""

from collections.abc import AsyncIterator
from typing import Annotated

from apps.sandbox.node.services.executor import NodeSandboxExecutor
from apps.sandbox.node.services.lsp import node_lsp_command, prepare_node_lsp_workspace
from core.capabilities.lsp_session import LspSessionManager
from core.di import ServiceDi, http_di, recipe, task_di


@recipe
async def lsp_manager() -> AsyncIterator[LspSessionManager]:
    manager = LspSessionManager(
        command_factory=node_lsp_command,
        extra_prepare=prepare_node_lsp_workspace,
        public_ws_prefix="/exec/api/v1/lsp/ws",
    )
    yield manager
    await manager.aclose()


class SandboxNodeDi(ServiceDi, recipes=(lsp_manager,)):
    executor: NodeSandboxExecutor
    lsp_manager: LspSessionManager


Di = Annotated[SandboxNodeDi, http_di(SandboxNodeDi), task_di(SandboxNodeDi)]
