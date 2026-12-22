"""Строгая проверка обязательных полей JSON-ответа."""

from core.types import JsonObject, JsonValue, require_json_array, require_json_object


def integer_value(value: JsonValue, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AssertionError(f"{field_name} must be an int")
    return value


def required_string(payload: JsonObject, key: str) -> str:
    value = payload[key]
    if not isinstance(value, str) or value == "":
        raise AssertionError(f"{key} must be a non-empty string")
    return value


def object_rows(payload: JsonObject, key: str) -> list[JsonObject]:
    rows = require_json_array(payload[key], key)
    return [require_json_object(row, f"{key}[{index}]") for index, row in enumerate(rows)]
