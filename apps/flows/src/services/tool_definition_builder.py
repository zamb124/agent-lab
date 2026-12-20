"""Build ToolDefinition from a process BaseTool instance."""

from __future__ import annotations

from apps.flows.src.models.tool_contracts import ToolDefinition
from apps.flows.src.tools.base import BaseTool, sanitize_tool_name

BUILTIN_TOOL_DEFINITION_VERSION = 1
BUILTIN_TOOL_DEFINITION_SEMVER = "1.0.0"


def build_tool_definition_from_base_tool(tool: BaseTool) -> ToolDefinition:
    """Map BaseTool metadata into an immutable ToolDefinition contract."""
    tool_name = tool.name.strip()
    if not tool_name:
        raise ValueError("BaseTool.name is required")
    description = tool.description.strip()
    if not description:
        raise ValueError(f"BaseTool '{tool_name}' description is required")

    input_schema = tool.input_schema
    if input_schema.get("type") != "object":
        raise ValueError(
            f"BaseTool '{tool_name}' parameters root type must be object, "
            + f"got {input_schema.get('type')!r}"
        )

    # ToolDefinition owns validation of effects, idempotency, argument sources and approval.
    return ToolDefinition.model_validate(
        {
            "definition_id": tool_name,
            "version": BUILTIN_TOOL_DEFINITION_VERSION,
            "machine_name": sanitize_tool_name(tool_name),
            "title": tool_name,
            "description": description,
            "canonical_input_schema": input_schema,
            "canonical_output_schema": tool.result_schema,
            "argument_sources": tool.argument_sources,
            "effects": tool.effects,
            "confirmation_floor": tool.confirmation_floor,
            "idempotency": tool.idempotency,
            "executor_kind": "trusted_builtin",
            "provenance": {
                "owner": "platform",
                "trust": "platform",
                "semver": BUILTIN_TOOL_DEFINITION_SEMVER,
            },
        },
    )
