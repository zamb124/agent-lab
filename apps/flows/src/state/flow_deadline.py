"""
Wall-clock дедлайн для одного run flow (связка с ExecutionState.flow_deadline_monotonic).
"""

from __future__ import annotations

import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from apps.flows.src.models.execution_limits import get_flow_execution_wall_time_cap_seconds
from apps.flows.src.state.execution_state import ExecutionState


def apply_flow_wall_clock_deadline(state: ExecutionState, timeout_seconds: int) -> None:
    """
    Устанавливает state.flow_deadline_monotonic = now + min(timeout, cap).
    """
    if timeout_seconds < 1:
        raise ValueError("timeout_seconds must be >= 1")
    cap = get_flow_execution_wall_time_cap_seconds()
    eff = min(int(timeout_seconds), cap)
    state.flow_timeout_effective_seconds = eff
    state.flow_deadline_monotonic = time.monotonic() + float(eff)


_NODE_DEADLINE: ContextVar[float | None] = ContextVar("flows_node_deadline", default=None)


@contextmanager
def node_deadline(seconds: int) -> Generator[None, None, None]:
    """A nested node cannot extend its parent. Never serialize process-local clock readings."""
    parent = _NODE_DEADLINE.get()
    deadline = time.monotonic() + seconds
    token = _NODE_DEADLINE.set(deadline if parent is None else min(deadline, parent))
    try:
        yield
    finally:
        _NODE_DEADLINE.reset(token)


def execution_expiry(state: ExecutionState, lifetime_seconds: int) -> int:
    """Convert the tightest remaining local deadline to the signed Unix expiry."""
    now = time.monotonic()
    remaining = float(min(lifetime_seconds, get_flow_execution_wall_time_cap_seconds()))
    for deadline in (state.flow_deadline_monotonic, _NODE_DEADLINE.get()):
        if deadline is not None:
            remaining = min(remaining, deadline - now)
    if remaining <= 0:
        raise TimeoutError("Flow execution deadline exceeded")
    return int(time.time() + remaining)
