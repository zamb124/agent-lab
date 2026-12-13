"""
Context - глобальный асинхронный контекст для запросов.
"""

from __future__ import annotations

from core.context.command import (
    current_command_event_id,
    reset_command_event_id,
    set_command_event_id,
)
from core.context.context import (
    clear_context,
    get_context,
    require_active_company,
    require_context,
    reset_context,
    resolve_namespace_or_raise,
    set_context,
)

__all__ = [
    "set_context",
    "get_context",
    "require_context",
    "require_active_company",
    "resolve_namespace_or_raise",
    "clear_context",
    "reset_context",
    "current_command_event_id",
    "set_command_event_id",
    "reset_command_event_id",
]
