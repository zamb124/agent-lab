"""Only company-owned bindings vary between invocations of the same Sandbox build."""

from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.tools.base import tool_sdk_method_name
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityDefinition
from core.context import get_context
from core.types import JsonObject


def tool_capability_definition(
    *,
    tool_id: str,
    title: str | None,
    description: str | None,
    input_schema: JsonObject,
    tags: list[str],
    output_schema: JsonObject,
) -> CapabilityDefinition:
    return CapabilityDefinition(
        name=f"tools.{tool_id}",
        title=title or tool_id,
        description=description or f"Platform tool {tool_id}",
        input_schema=input_schema,
        output_schema=output_schema,
        languages=list(CAPABILITY_LANGUAGES),
        tags=["tools", *tags],
        sdk_namespace="tools",
        sdk_method=tool_sdk_method_name(tool_id),
    )


async def company_tools(allowed_capabilities: list[str] | None) -> list[CapabilityDefinition]:
    context = get_context()
    if context is None or context.active_company is None:
        return []
    builtin_ids = builtin_tool_ids()
    if allowed_capabilities is None:
        references = await ToolReference.list_by_tool_id_asc(limit=10000)
    else:
        selected = {
            name.removeprefix("tools.") for name in allowed_capabilities
            if name.startswith("tools.") and name != "tools."
        } - builtin_ids
        if not selected:
            return []
        references = list((await ToolReference.found_unique_by_tool_ids(sorted(selected))).values())
    return [
        tool_capability_definition(
            tool_id=tool.tool_id,
            title=tool.title or tool.name,
            description=tool.description,
            input_schema=tool.effective_parameters_schema(),
            output_schema=tool.mcp_output_schema or {"description": "JSON result of the company tool."},
            tags=tool.tags or ["misc"],
        )
        for tool in references
        if tool.tool_id not in builtin_ids and tool.parameters_schema is not None
    ]
