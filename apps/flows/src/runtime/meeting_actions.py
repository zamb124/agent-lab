"""Worktracker actions in an employee meeting. One creation per exact request per turn."""

from __future__ import annotations

from apps.flows.src.durable_execution import hash_state_json
from core.clients.llm import LLMToolCall
from core.types import require_json_object
from core.worktracker.receipts import CREATE_WORK_ITEM


def unique_meeting_calls(calls: list[LLMToolCall]) -> list[LLMToolCall]:
    """Collapse identical writes before recording the assistant message and starting its wave."""
    seen: set[str] = set()
    unique: list[LLMToolCall] = []
    for call in calls:
        if call.name == CREATE_WORK_ITEM:
            key = hash_state_json(require_json_object(call.arguments, "tool_args"))
            if key in seen:
                continue
            seen.add(key)
        unique.append(call)
    return unique
