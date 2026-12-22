"""Структурированная нода передаёт в граф только проверенное значение."""

from pathlib import Path

import pytest
from a2a.types import TaskArtifactUpdateEvent

from apps.flows.src.runtime.runners.llm_runner import parse_structured_output
from core.clients.llm.mock import MockLLM
from core.types import JsonObject, parse_json_object

_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {"action": {"enum": ["done", "retry"]}},
    "required": ["action"],
    "additionalProperties": False,
}


@pytest.mark.parametrize("content", ["plain text", "null", "{}", '{"action":"unknown"}', '{"action":"done","x":1}'])
def test_structured_output_rejects_invalid_result(content: str) -> None:
    with pytest.raises(ValueError, match="llm.structured_output"):
        _ = parse_structured_output(content, _SCHEMA)


def test_structured_output_returns_validated_value() -> None:
    assert parse_structured_output('{"action":"done"}', _SCHEMA) == {"action": "done"}


@pytest.mark.asyncio
async def test_networkle_analysis_schema_accepts_generated_test_response() -> None:
    path = Path(__file__).resolve().parents[3] / "apps/flows/bundles/networkle/schemas/analyze.output_schema.json"
    schema = parse_json_object(path.read_bytes(), "networkle.analyze")
    model = MockLLM()
    content = "".join([
        event.artifact.parts[0].text
        async for event in model.stream(
            messages=["NETWORKLE"],
            response_format={"type": "json_schema", "json_schema": {"schema": schema}},
        )
        if isinstance(event, TaskArtifactUpdateEvent) and event.artifact.name == "response"
    ])
    result = parse_structured_output(content, schema)
    assert isinstance(result, dict)
    assert result["note"] is None
    assert result["entities"] == []
