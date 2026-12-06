"""DI workload python: исполнение Python-кода в sandbox."""

from collections.abc import AsyncIterator
from typing import Annotated

from apps.sandbox.python.services.executor import PythonSandboxExecutor
from apps.sandbox.python.services.lsp import prepare_python_lsp_workspace, python_lsp_command
from core.capabilities.lsp_session import LspSessionManager
from core.config.models import ServerConfig
from core.di import ServiceDi, http_di, recipe, task_di


@recipe
async def executor(server: ServerConfig) -> AsyncIterator[PythonSandboxExecutor]:
    sandbox = PythonSandboxExecutor(server)
    yield sandbox
    await sandbox.aclose()


@recipe
async def lsp_manager() -> AsyncIterator[LspSessionManager]:
    manager = LspSessionManager(
        command_factory=python_lsp_command,
        extra_prepare=prepare_python_lsp_workspace,
        public_ws_prefix="/exec/api/v1/lsp/ws",
    )
    yield manager
    await manager.aclose()


class SandboxPythonDi(ServiceDi, recipes=(executor, lsp_manager)):
    executor: PythonSandboxExecutor
    lsp_manager: LspSessionManager


Di = Annotated[SandboxPythonDi, http_di(SandboxPythonDi), task_di(SandboxPythonDi)]
