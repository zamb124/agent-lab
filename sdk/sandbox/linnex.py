"""Вызовы инструментов из программы Python через канал гостевой VM."""

import json
import os
from threading import Lock

from pydantic import JsonValue, TypeAdapter

_response = TypeAdapter(dict[str, JsonValue])

_lock = Lock()
_calls = os.fdopen(3, "w", encoding="utf-8")
_replies = os.fdopen(4, encoding="utf-8")


def capability(name: str, /, **kwargs: JsonValue) -> JsonValue:
    message: dict[str, JsonValue] = {"name": name, "args": [], "kwargs": kwargs, "state": {}}
    with _lock:
        _ = _calls.write(json.dumps(message, allow_nan=False) + "\n")
        _calls.flush()
        reply = _response.validate_json(_replies.readline())
    if reply["status"] == "invalid_arguments":
        raise ValueError(reply["detail"])
    if reply["status"] != "ok":
        raise RuntimeError(f"capability {name} returned {reply['status']}")
    return reply["result"]


def complete(prompt: str) -> str:
    result = capability("llm.complete", prompt=prompt)
    text = result.get("text") if isinstance(result, dict) else None
    if not isinstance(text, str):
        raise RuntimeError("llm.complete requires a text response")
    return text
