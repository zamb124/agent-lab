"""
Механизм отмены выполнения flow.

CancellationToken проверяет сигнал отмены задачи компании.
Проверка rate-limited (не чаще раз в 0.5с) чтобы не нагружать Redis
при частых вызовах из LLM-стрима.

Токен доступен через ContextVar — не нужно менять сигнатуры.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from typing import TYPE_CHECKING

from apps.flows.config import get_settings
from core.capabilities.cancellation import CANCELLATION_POLL_SECONDS, TaskCancellation
from core.clients.redis_client import RedisClient
from core.context import require_context
from core.context.scope import require_active_company_id
from core.errors import FlowWallClockTimeoutError
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.identity.legal_access import ExecutionWatch

if TYPE_CHECKING:
    from apps.flows.src.state.execution_state import ExecutionState


class FlowCancelled(Exception):
    """Flow был отменен пользователем."""

    task_id: str

    def __init__(self, task_id: str):
        self.task_id = task_id
        super().__init__(f"Flow cancelled: task_id={task_id}")


class CancellationToken:
    """
    Проверяет сигнал отмены задачи компании с rate-limiting.

    Rate-limiting нужен потому что check вызывается из inner-loop LLM-стрима
    (после каждого SSE-чанка), и без лимита это десятки GET в секунду.
    """

    task_id: str
    marker: TaskCancellation
    _cancelled: bool
    _last_check_time: float
    _check_interval: float

    def __init__(
        self,
        task_id: str,
        redis_client: RedisClient,
        check_interval: float = CANCELLATION_POLL_SECONDS,
    ):
        self.task_id = task_id
        self.marker = TaskCancellation(require_active_company_id(), task_id, redis_client)
        self._cancelled = False
        self._last_check_time = 0.0
        self._check_interval = check_interval
        self._watch: ExecutionWatch | None = None

    async def _access_revoked(self) -> bool:
        context = require_context()
        company = context.active_company
        if not company or company.company_id != self.marker.company_id:
            return True
        if "agreement_id" not in company.metadata:
            # Admission was checked on claim. System and local fixtures have no agreement.
            return False
        try:
            if self._watch is None:
                self._watch = await ExecutionWatch.open(company, context.issued_at)
            await self._watch.check()
        except (PlatformAccessDeniedError, PlatformUnavailableError):
            return True
        return False

    async def is_cancelled(self) -> bool:
        if self._cancelled:
            return True
        now = time.monotonic()
        if now - self._last_check_time < self._check_interval:
            return False
        if await self.marker.is_cancelled() or await self._access_revoked():
            self._cancelled = True
        self._last_check_time = now
        return self._cancelled

    async def cancel(self) -> None:
        """Устанавливает ключ отмены в Redis."""
        await self.marker.cancel()
        self._cancelled = True

    async def cleanup(self) -> None:
        """Удаляет ключ отмены из Redis."""
        _ = await self.marker.redis.delete(self.marker.key)


_cancellation_token_var: ContextVar[CancellationToken | None] = ContextVar(
    "cancellation_token", default=None
)


def set_cancellation_token(token: CancellationToken | None) -> None:
    _ = _cancellation_token_var.set(token)


def get_cancellation_token() -> CancellationToken | None:
    return _cancellation_token_var.get()


async def check_cancellation(state: ExecutionState | None = None, *, refresh: bool = False) -> None:
    """
    Проверяет: wall-clock дедлайн run flow, затем отмена по Redis.

    Вызывается из _execute_loop, _react_loop и stream_turn.
    Бросает FlowWallClockTimeoutError или FlowCancelled.
    Если токен не установлен — отмена по Redis не проверяется.
    """
    if state is not None and state.flow_deadline_monotonic is not None:
        if time.monotonic() >= state.flow_deadline_monotonic:
            ts = state.flow_timeout_effective_seconds
            if ts is None:
                ts = get_settings().default_flow_timeout_seconds
            raise FlowWallClockTimeoutError(
                flow_id=state.session_flow_id,
                timeout_seconds=int(ts),
            )
    token = get_cancellation_token()
    if token is None:
        return
    if await (token.marker.is_cancelled() if refresh else token.is_cancelled()):
        raise FlowCancelled(token.task_id)
