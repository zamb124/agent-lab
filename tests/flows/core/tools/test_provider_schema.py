"""OpenAI strict parameters compiler."""

from __future__ import annotations

import pytest
from jsonschema.exceptions import ValidationError

from apps.flows.src.tools.json_schema_parameters import (
    pydantic_model_to_parameters_schema,
    validate_json_schema_instance,
)
from apps.flows.src.tools.provider_schema import compile_openai_strict_parameters
from apps.flows.tools.flows.flow_ui_tools import UIRenderArgs
from apps.flows.tools.mail.mail_tools import MailSendArgs
from core.types import JsonObject, require_json_object

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]


def test_compile_openai_strict_parameters_makes_all_properties_required() -> None:
    canonical: JsonObject = {
        "type": "object",
        "additionalProperties": True,
        "properties": {
            "required_field": {"type": "string", "description": "Required."},
            "optional_field": {"type": "integer", "description": "Optional."},
        },
        "required": ["required_field"],
    }
    compiled = compile_openai_strict_parameters(canonical)
    assert compiled["additionalProperties"] is False
    assert compiled["required"] == ["optional_field", "required_field"]
    properties = require_json_object(compiled["properties"], "compiled.properties")
    optional_field = require_json_object(properties["optional_field"], "optional_field")
    assert optional_field["type"] == ["integer", "null"]
    required_field = require_json_object(properties["required_field"], "required_field")
    assert required_field["type"] == "string"


def test_strict_render_schema_preserves_nullable_references() -> None:
    """Real recursive Flow UI schema. Groq rejected FlowUICondition.equals outside required."""
    canonical = pydantic_model_to_parameters_schema(UIRenderArgs)
    compiled = compile_openai_strict_parameters(canonical)
    assert canonical == pydantic_model_to_parameters_schema(UIRenderArgs)
    definitions = require_json_object(compiled["$defs"])
    condition = require_json_object(definitions["FlowUICondition"])
    assert condition["required"] == ["equals", "path"]
    for value in definitions.values():
        definition = require_json_object(value)
        if definition.get("type") == "object":
            assert definition["additionalProperties"] is False
            assert definition["required"] == sorted(require_json_object(definition["properties"]))
    validate_json_schema_instance(condition | {"$defs": definitions}, {"path": "active", "equals": None})


def test_strict_mail_schema_keeps_null_union_and_checks_attachments() -> None:
    compiled = compile_openai_strict_parameters(pydantic_model_to_parameters_schema(MailSendArgs))
    fields = require_json_object(compiled["properties"])
    args: JsonObject = dict.fromkeys(fields)
    args.update({
        "to_addresses": ["director@example.org"], "subject": "Отчёт", "body_text": "Во вложении",
        "attachments": [{"file_id": "file_report", "filename": "Итоги.xlsx", "content_type": "application/vnd.ms-excel"}],
    })
    validate_json_schema_instance(compiled, args)
    args["attachments"] = [{"file_id": "file_report"}]
    with pytest.raises(ValidationError):
        validate_json_schema_instance(compiled, args)
