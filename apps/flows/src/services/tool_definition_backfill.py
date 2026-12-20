"""Backfill ToolDefinition records from registered builtin BaseTool instances."""

from __future__ import annotations

from apps.flows.src.models.tool_contracts import ToolDefinition
from apps.flows.src.services.tool_definition_builder import (
    BUILTIN_TOOL_DEFINITION_SEMVER,
    BUILTIN_TOOL_DEFINITION_VERSION,
    build_tool_definition_from_base_tool,
)
from apps.flows.tools.builtin_catalog import builtin_tools

__all__ = [
    "BUILTIN_TOOL_DEFINITION_SEMVER",
    "BUILTIN_TOOL_DEFINITION_VERSION",
    "build_tool_definition_from_base_tool",
    "iter_builtin_tool_definitions",
]


def iter_builtin_tool_definitions() -> list[ToolDefinition]:
    definitions: list[ToolDefinition] = []
    for raw_tool in builtin_tools().values():
        if raw_tool.name.startswith("stock_"):
            continue
        definitions.append(build_tool_definition_from_base_tool(raw_tool))
    return definitions
