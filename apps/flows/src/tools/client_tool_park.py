"""Парковка волны client-tools: спек вызова уезжает клиентскому мосту в ClientToolsInterrupt.

Единая точка для всех инструментов, исполняемых клиентом (desktop local_* и browser
editor surfaces): сервер никогда не исполняет их сам — волна паркуется, клиент
возвращает батч ``application/vnd.platform.client-tool-results+json``.
"""

from __future__ import annotations

from typing import NoReturn

from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import get_active_tool_call_context
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from core.a2a.client_tools import ClientToolCallSpec
from core.types import JsonObject, require_json_object

CLIENT_TOOLS_QUESTION = "Выполняю локальные инструменты на вашем компьютере…"


def raise_client_tool_interrupt(
    tool_name: str,
    arguments: JsonObject,
    *,
    question: str = CLIENT_TOOLS_QUESTION,
) -> NoReturn:
    """Паркует волну: спек вызова уезжает клиентскому мосту в ``ClientToolsInterrupt``."""
    tool_context = get_active_tool_call_context()
    if tool_context is None:
        raise RuntimeError(f"{tool_name} requires active durable tool call context")
    spec = ClientToolCallSpec(
        tool_call_id=tool_context.tool_call_id,
        name=tool_name,
        arguments=require_json_object(arguments, f"{tool_name}.arguments"),
        node_id=tool_context.node_id,
    )
    raise FlowInterrupt(
        body=ClientToolsInterrupt(
            question=question,
            calls=[spec],
        )
    )


__all__ = ["CLIENT_TOOLS_QUESTION", "raise_client_tool_interrupt"]
