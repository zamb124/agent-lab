"""Send the original agent prompts to the platform's metered language model."""

import json

from jsonschema import validate
from linnex import capability


def call_llm_json(system: str, user: str, schema: dict, schema_name: str) -> dict:
    result = capability(
        "llm.complete",
        system=f"{system}\nReturn only JSON matching {schema_name}: {json.dumps(schema)}",
        prompt=user,
    )
    content = json.loads(result["text"])
    validate(content, schema)
    return content
