"""Compile tool parameters for strict calls without mutating the validation schema."""

from __future__ import annotations

from core.types import JsonObject, JsonValue, require_json_object


def compile_openai_strict_parameters(canonical: JsonObject) -> JsonObject:
    """Compile every inline and named schema. References stay symbolic, including cycles."""
    if canonical.get("type") != "object":
        raise ValueError("canonical_input_schema root must be type=object")
    if not isinstance(canonical.get("properties"), dict):
        raise ValueError("canonical_input_schema must include properties object")
    return _compile(canonical)


def _compile(node: JsonObject) -> JsonObject:
    out = node.copy()
    _ = out.pop("default", None)
    _ = out.pop("x-tool-setting", None)
    definitions = node.get("$defs")
    if isinstance(definitions, dict):
        out["$defs"] = {
            name: _compile(require_json_object(definition, f"$defs.{name}"))
            for name, definition in definitions.items()
        }
    items = node.get("items")
    if isinstance(items, dict):
        out["items"] = _compile(items)
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        variants = node.get(key)
        if isinstance(variants, list):
            out[key] = [_compile(require_json_object(variant, key)) for variant in variants]
    if node.get("type") == "object":
        properties = require_json_object(node.get("properties", {}), "properties")
        required = node.get("required", [])
        if not isinstance(required, list):
            raise ValueError("required must be an array")
        fields: JsonObject = {}
        for name, value in properties.items():
            child = _compile(require_json_object(value, f"properties.{name}"))
            fields[name] = child if name in required else _nullable(child)
        out["properties"] = fields
        if fields:
            out["required"] = sorted(fields)
        else:
            _ = out.pop("required", None)
        out["additionalProperties"] = False
    return out


def _nullable(node: JsonObject) -> JsonObject:
    kind = node.get("type")
    if kind == "null":
        return node
    if "enum" not in node and "const" not in node:
        if isinstance(kind, str) and kind != "object":
            return {**node, "type": [kind, "null"]}
        if isinstance(kind, list):
            return node if "null" in kind else {**node, "type": [*kind, "null"]}
    variants = node.get("anyOf")
    if isinstance(variants, list):
        if any(isinstance(item, dict) and item.get("type") == "null" for item in variants):
            return node
        return {**node, "anyOf": [*variants, {"type": "null"}]}
    alternatives: list[JsonValue] = [node, {"type": "null"}]
    return {"anyOf": alternatives}
