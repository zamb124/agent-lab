"""Спеки импорта builtin tools для runtime registries."""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from pydantic import TypeAdapter

from core.capabilities.catalog import DOMAINS

BUILTIN_INDEX = Path(__file__).with_name("builtin_index.json")


@lru_cache(maxsize=1)
def builtin_modules() -> Mapping[str, tuple[str, ...]]:
    """Read the generated import index without importing tool implementations."""
    modules = TypeAdapter(dict[str, tuple[str, ...]]).validate_json(BUILTIN_INDEX.read_bytes())
    if not modules or any(
        not module.startswith(("apps.flows.tools.", "apps.flows.src.tools.")) or not names
        for module, names in modules.items()
    ):
        raise ValueError("Invalid builtin tool index")
    return MappingProxyType(modules)


@lru_cache(maxsize=1)
def builtin_tool_ids() -> frozenset[str]:
    """Возвращает канонические id, зарезервированные для доверенных platform tools."""
    explicit = (name for group in builtin_modules().values() for name in group)
    generated = (
        method.definition.tool_id
        for domain in DOMAINS
        for method in domain
        if method.definition.tool_id is not None
    )
    return frozenset((*explicit, *generated))


def require_not_builtin_tool_id(tool_id: str, *, source: str) -> None:
    """SQL/MCP не владеют id platform builtin: иначе delete tuples снимает tool из picker."""
    if tool_id in builtin_tool_ids():
        raise ValueError(f"{source} must not use platform builtin tool_id {tool_id!r}")


__all__ = ["BUILTIN_INDEX", "builtin_modules", "builtin_tool_ids", "require_not_builtin_tool_id"]
