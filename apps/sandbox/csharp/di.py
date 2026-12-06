"""DI workload csharp: исполнение C#-кода в sandbox."""

from collections.abc import AsyncIterator
from typing import Annotated

from apps.sandbox.csharp.services.executor import CsharpSandboxExecutor
from apps.sandbox.csharp.services.lsp import csharp_lsp_command, prepare_csharp_lsp_workspace
from core.capabilities.lsp_session import LspSessionManager
from core.di import ServiceDi, http_di, recipe, task_di


@recipe
async def lsp_manager() -> AsyncIterator[LspSessionManager]:
    manager = LspSessionManager(
        command_factory=csharp_lsp_command,
        extra_prepare=prepare_csharp_lsp_workspace,
        public_ws_prefix="/exec/api/v1/lsp/ws",
    )
    yield manager
    await manager.aclose()


class SandboxCsharpDi(ServiceDi, recipes=(lsp_manager,)):
    executor: CsharpSandboxExecutor
    lsp_manager: LspSessionManager


Di = Annotated[SandboxCsharpDi, http_di(SandboxCsharpDi), task_di(SandboxCsharpDi)]
