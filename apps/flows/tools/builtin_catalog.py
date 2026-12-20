"""Инструменты Flows из доменных деклараций Sandbox."""

import importlib
from collections.abc import Iterator, Mapping
from copy import copy
from functools import lru_cache
from types import MappingProxyType

from apps.flows.src.tools.sandbox_tool import SandboxTool, sandbox_tool
from apps.flows.tools.builtin_specs import builtin_modules
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.capabilities.catalog import DOMAINS, runtime_definitions
from core.capabilities.models import CapabilityDefinition
from core.imports import imported_attr


def _domain_tools() -> Iterator[SandboxTool]:
    for domain in DOMAINS:
        for method in domain:
            definition = method.definition
            name = definition.tool_id
            if name is None:
                continue
            sdk_name = definition.name if method.connected and not domain.tool_only else f"tools.{name}"
            yield sandbox_tool(
                name=name,
                description=definition.description,
                tags=list(method.tool_tags),
                parameters_model=method.payload,
                output_schema=definition.output_schema,
                permission=list(STANDARD_USER_TOOL_GROUPS) if method.standard_groups else None,
                effects=list(method.effects),
                confirmation_floor=method.confirmation_floor,
                codegen_capability=sdk_name if method.codegen else None,
            )


@lru_cache(maxsize=1)
def builtin_tools() -> Mapping[str, SandboxTool]:
    """Unbound platform tools shared by registry bootstrap and delegation checks."""
    return assemble_tools(builtin_modules(), runtime_definitions())


def assemble_tools(
    modules: Mapping[str, tuple[str, ...]], native: list[CapabilityDefinition]
) -> Mapping[str, SandboxTool]:
    """Resolve the same checked index during generation and at runtime."""
    tools: dict[str, SandboxTool] = {}
    for module_name, names in modules.items():
        module = importlib.import_module(module_name)
        for attr_name in names:
            tool = imported_attr(module, attr_name, SandboxTool)
            if not isinstance(tool, SandboxTool) or tool.name != attr_name or tool.name in tools:
                raise TypeError(f"Invalid or duplicate builtin tool {module_name}.{attr_name}")
            tools[tool.name] = tool
    for operation in native:
        if operation.tool_id is None:
            continue
        tool = copy(tools[operation.tool_id])
        if tool.output_schema is not None:
            raise ValueError(f"Duplicate native output schema: {operation.tool_id}")
        tool.output_schema = operation.output_schema
        tools[operation.tool_id] = tool
    for tool in _domain_tools():
        if not tool.name.strip() or tool.name in tools:
            raise TypeError(f"Invalid or duplicate domain tool {tool.name}")
        tools[tool.name] = tool
    return MappingProxyType(tools)
