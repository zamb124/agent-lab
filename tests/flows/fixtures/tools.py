from __future__ import annotations

from apps.flows.src.models import ToolReference
from apps.flows.src.models.enums import CodeMode
from apps.flows.src.models.resource import ResourceDefinition, ResourceType
from core.integrations.mcp import mcp_parameters_schema_hash, mcp_tool_reference_id
from core.types import JsonObject


def empty_parameters_schema() -> JsonObject:
    return {
        "type": "object",
        "properties": {},
        "required": [],
    }


def mcp_tool_reference(server_id: str, tool_name: str) -> ToolReference:
    parameters_schema = empty_parameters_schema()
    return ToolReference(
        tool_id=mcp_tool_reference_id(server_id, tool_name),
        title=tool_name,
        description=f"MCP tool {tool_name}",
        code_mode=CodeMode.MCP_TOOL,
        mcp_server_id=server_id,
        mcp_tool_name=tool_name,
        mcp_schema_hash=mcp_parameters_schema_hash(parameters_schema),
        mcp_schema_version="1",
        parameters_schema=parameters_schema,
    )


def captured_tool_names(call: JsonObject) -> set[str]:
    names: set[str] = set()
    raw_tools = call.get("tools")
    if not isinstance(raw_tools, list):
        return names
    for tool in raw_tools:
        if not isinstance(tool, dict):
            continue
        direct = tool.get("name")
        if isinstance(direct, str) and direct.strip():
            names.add(direct)
            continue
        function = tool.get("function")
        if isinstance(function, dict):
            function_name = function.get("name")
            if isinstance(function_name, str) and function_name.strip():
                names.add(function_name)
    return names


async def shared_resource(resource_id: str, resource_type: ResourceType, config: JsonObject) -> str:
    _ = await ResourceDefinition.set(
        ResourceDefinition(resource_id=resource_id, resource_type=resource_type, config=config)
    )
    return resource_id
