"""Read JSON tool results from the same A2A messages as the flow runner."""

from a2a.helpers.proto_helpers import get_message_text

from apps.flows.src.state import ExecutionState
from core.a2a import mapping_from_struct
from core.types import JsonObject, parse_json_object


def tool_payloads(state: ExecutionState) -> list[JsonObject]:
    return [
        parse_json_object(get_message_text(message), "tool_message")
        for message in state.messages
        if message.HasField("metadata")
        and mapping_from_struct(message.metadata).get("tool_call_id") is not None
    ]
