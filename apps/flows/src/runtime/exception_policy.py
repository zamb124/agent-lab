"""
Обработка исключений ноды и ответа инструмента.
"""

from __future__ import annotations

import asyncio
import re

from pydantic import ValidationError

from apps.flows.src.runtime.exceptions import BreakpointInterrupt, FlowInterrupt, RemoteTaskParked
from apps.flows.src.state.cancellation import FlowCancelled
from core.types import JsonObject, JsonValue, require_json_array


def normalize_allow_types(raw: JsonValue | None) -> list[str]:
    """Нормализует whitelist имён классов из конфига ноды (dict)."""
    if raw is None:
        return []
    try:
        items = require_json_array(raw, "exception_allow_types")
    except ValueError as exc:
        raise TypeError("exception_allow_types: expected list[str]") from exc
    out: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise TypeError(
                f"exception_allow_types: item must be str, got {type(item).__name__}"
            )
        s = item.strip()
        if s:
            out.append(s)
    return out


def node_exception_policy(config: JsonObject) -> tuple[bool, list[str]]:
    """Читает флаги из сырого config ноды (как у BaseNode.config)."""
    raw_enabled = config.get("exception_as_response")
    if raw_enabled is None:
        enabled = False
    elif isinstance(raw_enabled, bool):
        enabled = raw_enabled
    else:
        raise TypeError("exception_as_response: expected bool")
    allow_types = normalize_allow_types(config.get("exception_allow_types"))
    return enabled, allow_types


def should_absorb_exception(
    exc: BaseException,
    *,
    enabled: bool,
    allow_types: list[str],
) -> bool:
    """
    Возвращает True, если исключение следует обработать как ответ (запись в execution_exceptions),
    а не пробрасывать.

    FlowInterrupt, BreakpointInterrupt, отмена и системные выходы никогда не поглощаются.
    При enabled=False всегда False.
    При пустом allow_types и enabled=True поглощается любое остальное исключение.
    Иначе поглощается только если type(exc).__name__ входит в allow_types.
    """
    if not enabled:
        return False
    if isinstance(exc, (FlowInterrupt, BreakpointInterrupt, FlowCancelled, RemoteTaskParked)):
        return False
    if isinstance(exc, asyncio.CancelledError):
        return False
    if isinstance(exc, (SystemExit, KeyboardInterrupt)):
        return False
    if not allow_types:
        return True
    return type(exc).__name__ in allow_types


_CREDENTIAL = re.compile(
    r"""(?i)(\bbearer\s+|\b(?:api[_-]?key|password|token|secret|authorization)["']?\s*[:=]\s*["']?)(?:bearer\s+)?[^\s,;"']+"""
)


def tool_error_message(exc: Exception) -> str:
    """Short corrective detail, without validation inputs or a traceback, for history and replay."""
    if isinstance(exc, ValidationError):
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        detail = "; ".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in errors[:5]
        )
    else:
        detail = str(exc).partition("\n")[0]
    return _CREDENTIAL.sub(r"\1[redacted]", detail)[:1500]
