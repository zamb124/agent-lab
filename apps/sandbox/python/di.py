"""DI workload python: исполнение Python-кода в sandbox."""

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Annotated

from apps.sandbox.python.services.executor import PythonSandboxExecutor
from apps.sandbox.python.services.lsp import prepare_python_lsp_workspace, python_lsp_command
from core.capabilities.lsp_session import LspSessionManager
from core.config.models import ServerConfig
from core.di import ServiceDi, http_di, recipe, task_di
from core.logging import get_logger
from core.utils.background import run_with_log_context

logger = get_logger(__name__)

_LOOP_LAG_WARN_SECONDS = 1.0
_LOOP_LAG_TICK_SECONDS = 1.0


async def _loop_lag_monitor() -> None:
    """Замер отставания event loop: wedged loop виден в логах до restart супервизором."""
    expected = time.monotonic() + _LOOP_LAG_TICK_SECONDS
    while True:
        await asyncio.sleep(_LOOP_LAG_TICK_SECONDS)
        now = time.monotonic()
        lag = now - expected
        expected = now + _LOOP_LAG_TICK_SECONDS
        if lag >= _LOOP_LAG_WARN_SECONDS:
            logger.warning("sandbox.loop_lag", workload="python", lag_seconds=round(lag, 3))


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


@recipe
async def loop_lag() -> AsyncIterator[None]:
    """Lifecycle-наблюдаемость зависания loop; реакция — health-restart супервизора."""
    task = run_with_log_context(
        _loop_lag_monitor(),
        name="sandbox.loop_lag.python",
        background_kind="supervision",
    )
    yield
    _ = task.cancel()


class SandboxPythonDi(ServiceDi, recipes=(executor, lsp_manager)):
    executor: PythonSandboxExecutor
    lsp_manager: LspSessionManager


Di = Annotated[SandboxPythonDi, http_di(SandboxPythonDi), task_di(SandboxPythonDi)]
