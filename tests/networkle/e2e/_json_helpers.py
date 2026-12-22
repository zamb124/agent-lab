"""Сужение JSON-ответов NETWORKLE E2E тестов."""

from __future__ import annotations

from typing import cast

from httpx2 import Response


def json_object(response_payload: object) -> dict[str, object]:
    if not isinstance(response_payload, dict):
        raise AssertionError("expected JSON object response")
    return cast(dict[str, object], response_payload)


def object_dict(value: object, *, field: str = "value") -> dict[str, object]:
    if not isinstance(value, dict):
        raise AssertionError(f"{field} must be a dict")
    return cast(dict[str, object], value)


def object_list(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    rows: list[dict[str, object]] = []
    for item in cast(list[object], value):
        if isinstance(item, dict):
            rows.append(cast(dict[str, object], item))
    return rows


def optional_object_dict(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return cast(dict[str, object], value)
    return {}


def object_str(value: object, *, field: str = "value") -> str:
    if not isinstance(value, str):
        raise AssertionError(f"{field} must be a string")
    return value


def analysis_output(
    *,
    note: dict[str, object] | None,
    entities: list[dict[str, object]],
    relationships: list[dict[str, object]],
) -> dict[str, object]:
    """Ответ networkle/analyze для заметки без вложений."""
    def entity(fields: dict[str, object]) -> dict[str, object]:
        return {"attributes": {}, "confidence": 0.9, **fields}

    return {
        "note": entity(note) if note is not None else None,
        "entities": [entity(item) for item in entities],
        "relationships": relationships,
        "metadata": {"dates_mentioned": [], "places_mentioned": [], "key_topics": []},
        "attachment_summaries": [],
    }


def string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in cast(list[object], value) if isinstance(item, str)]


def http_json(response: Response) -> dict[str, object]:
    return json_object(cast(object, response.json()))


def int_field(payload: dict[str, object], field: str) -> int:
    value = payload.get(field)
    if not isinstance(value, int):
        raise AssertionError(f"{field} must be an int")
    return value


def bool_field(payload: dict[str, object], field: str) -> bool:
    value = payload.get(field)
    if not isinstance(value, bool):
        raise AssertionError(f"{field} must be a bool")
    return value


def detail_text(response: Response) -> str:
    return str(http_json(response).get("detail"))


def float_field(payload: dict[str, object], key: str) -> float:
    value = payload[key]
    if not isinstance(value, (int, float)):
        raise AssertionError(f"{key} must be float")
    return float(value)
