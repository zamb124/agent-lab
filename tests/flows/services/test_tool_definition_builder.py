"""ToolDefinition is checked against the actual trusted registry, including native tools."""

import pytest
from pydantic import ValidationError

from apps.flows.src.models.tool_contracts import ToolDefinition
from apps.flows.src.services.tool_definition_builder import build_tool_definition_from_base_tool
from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities.catalog import DOMAINS, runtime_definitions

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


def test_definition_preserves_owner_schema_and_effects() -> None:
    catalog = builtin_tools()
    definitions = [op.definition for domain in DOMAINS for op in domain] + runtime_definitions()
    bound = {item.tool_id: item for item in definitions if item.tool_id is not None}
    assert bound and bound.keys() <= catalog.keys()
    for name, tool in catalog.items():
        definition = build_tool_definition_from_base_tool(tool)
        assert definition.definition_id == name == definition.machine_name
        assert definition.effects == tool.effects
        assert definition.argument_sources == tool.argument_sources
        assert definition.confirmation_floor == tool.confirmation_floor
        assert definition.idempotency == tool.idempotency
        assert definition.executor_kind == "trusted_builtin"
        if name in bound:
            assert definition.canonical_input_schema == bound[name].input_schema
            assert definition.canonical_output_schema == bound[name].output_schema
        if tool.output_schema is None:
            assert "additionalProperties" not in definition.canonical_output_schema


@pytest.mark.parametrize(
    "field,value",
    [
        ("effects", ["unknown"]),
        ("confirmation_floor", "skip"),
        ("argument_sources", {"body": "other"}),
        ("idempotency", "unknown"),
    ],
)
def test_invalid_declaration_rejected(field, value) -> None:
    definition = build_tool_definition_from_base_tool(builtin_tools()["sync_send_message"])
    assert definition.effects == ["external_send"] and definition.confirmation_floor == "preview"
    with pytest.raises(ValidationError) as caught:
        ToolDefinition.model_validate({**definition.model_dump(), field: value})
    assert caught.value.errors()[0]["loc"][0] == field
