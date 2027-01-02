"""Materialize independent SDK programs. The catalog is only an input at insertion."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from copy import deepcopy
from functools import lru_cache

from apps.flows.src.models.enums import CodeMode
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.tools.base import BaseTool
from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities import CAPABILITY_LANGUAGE_SET
from core.types import JsonObject


def tool_source(operation: str, language: str = "python") -> str:
    """One exact forwarding function for each guest SDK. Never interpolate executable input."""
    target = json.dumps(operation, ensure_ascii=False)
    match language:
        case "python":
            return f"async def run(args, state):\n    return await tools.call({target}, **args)\n"
        case "javascript" | "typescript":
            return f"async function run(args, state) {{\n  return await tools.call({target}, args);\n}}\n"
        case "go":
            return (
                "package main\n\nfunc run(args map[string]any, state map[string]any) (any, error) {\n"
                f"    return tools.Call({target}, args)\n}}\n"
            )
        case "csharp":
            return (
                "using System.Collections.Generic;\nusing System.Threading.Tasks;\n\n"
                "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
                f"{{\n    return await tools.Call({target}, args);\n}}\n"
            )
        case _:
            raise ValueError(f"Unknown SDK language: {language}")


@lru_cache(maxsize=len(CAPABILITY_LANGUAGE_SET))
def _forwarders(language: str) -> dict[str, str]:
    return {
        tool_source(name, language): name
        for name, tool in builtin_tools().items()
        if tool.listed_in_platform_tool_docs
    }


def direct_operation(code: str, language: str, entrypoint: str | None) -> str | None:
    """Compare the complete text, including whitespace. Never use a client-supplied target."""
    if entrypoint not in (None, "run") or language not in CAPABILITY_LANGUAGE_SET:
        return None
    return _forwarders(language).get(code)


def tool_template(operation: BaseTool) -> ToolReference:
    permission = operation.permission
    return ToolReference(
        tool_id=operation.name, title=operation.name, description=operation.description,
        code=tool_source(operation.name) if operation.listed_in_platform_tool_docs else None,
        entrypoint="run" if operation.listed_in_platform_tool_docs else None,
        parameters_schema=deepcopy(operation.parameters),
        output_schema=deepcopy(operation.output_schema),
        tags=list(operation.get_tags()), react_role=operation.react_role,
        permission=[permission] if isinstance(permission, str) else list(permission or ()),
    )


async def select_tools(names: Collection[str]) -> dict[str, ToolReference]:
    """Resolve declarations locally and fetch company templates in one scoped query."""
    catalog = builtin_tools()
    selected = {name: tool_template(catalog[name]) for name in names if name in catalog}
    company_names = sorted(set(names).difference(selected))
    if company_names:
        for name, ref in (await ToolReference.found_unique_by_tool_ids(company_names)).items():
            if ref.code_mode != CodeMode.MCP_TOOL and (not ref.code or not ref.code.strip()):
                continue
            selected[name] = ref
    return selected


async def copy_tool(tool_id: str) -> ToolReference | None:
    return (await select_tools([tool_id])).get(tool_id)


def copy_program_to_node(node: JsonObject, template: ToolReference) -> None:
    """A code node owns the chosen source and SDK bindings, including non-Python entrypoints."""
    if not template.code or not template.code.strip():
        raise ValueError(f"Tool {template.tool_id!r} has no code for this node")
    document = template.document()
    node["code"] = template.code
    node["language"] = template.language
    _ = node.pop("program_id", None)
    if template.entrypoint:
        node["entrypoint"] = template.entrypoint
    for key in (
        "tools", "parameters_schema", "output_schema", "description", "input_mapping", "output_mapping",
        "state_mapping", "resources",
    ):
        if node.get(key) is None and key in document:
            node[key] = document[key]


async def snapshot_tool(
    item: JsonObject, *, selections: Mapping[str, ToolReference] | None = None,
) -> JsonObject:
    """An explicit source always wins, even when its local name matches an SDK operation."""
    if item.get("code_mode") == "mcp_tool" or item.get("node_type") not in (None, "code"):
        return item
    tool_id = item.get("tool_id")
    if not isinstance(tool_id, str) or not tool_id:
        raise ValueError("tool_id is required")
    if ToolReference.selection_id(item) is not None:
        ref = await copy_tool(tool_id) if selections is None else selections.get(tool_id)
        if ref is None:
            raise ValueError(f"Tool {tool_id!r} not found in library")
        item = ref.with_overrides(item)
    else:
        item = ToolReference.local_fields(item)
    _ = ToolReference.model_validate(item).effective_parameters_schema()
    return item
