"""Roundtrip tests for tool contract models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.src.models.tool_contracts import ToolDefinition
from core.types import JsonObject


def _sample_definition() -> ToolDefinition:
    input_schema: JsonObject = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"entity_id": {"type": "string"}},
        "required": ["entity_id"],
    }
    output_schema: JsonObject = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"entity_id": {"type": "string"}},
        "required": ["entity_id"],
    }
    return ToolDefinition(
        definition_id="networkle.note.create",
        machine_name="networkle_create_note",
        title="Create NETWORKLE note",
        description="Creates one note on an entity.",
        canonical_input_schema=input_schema,
        canonical_output_schema=output_schema,
        argument_sources={"entity_id": "model", "text": "model"},
        effects=["create"],
        required_scopes=["networkle.notes:create"],
        confirmation_floor="preview",
        idempotency="required",
        executor_kind="sandbox_code",
        limits={"wall_time_ms": 5000},
    )


def test_tool_definition_roundtrip() -> None:
    definition = _sample_definition()
    restored = ToolDefinition.model_validate(definition.model_dump(mode="json"))
    assert restored == definition


@pytest.mark.parametrize("unsupported", [
    {"executor_kind": "trusted_builtin"}, {"version": 1}, {"provenance": {"trust": "platform"}}
])
def test_contract_does_not_accept_source_trust_or_catalog_versions(unsupported: JsonObject) -> None:
    with pytest.raises(ValidationError):
        ToolDefinition.model_validate({**_sample_definition().model_dump(), **unsupported})
