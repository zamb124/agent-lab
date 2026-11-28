"""Проводной контракт client-tool-results: исполнение локальных инструментов клиентом.

Клиентский мост (desktop companion, CLI) выполняет инструменты ``local_*`` на своей
машине, пока ReAct-цикл припаркован серверным ``ClientToolsInterrupt``. Вверх
(client → agent) идёт обычное Message с единственным ``data`` Part
``application/vnd.platform.client-tool-results+json`` — батч результатов на все
вызовы припаркованной волны.
"""

from __future__ import annotations

from a2a.types import Message
from pydantic import Field

from core.a2a.codec import get_part_data, part_has_data, part_has_text
from core.files.file_ref import FileRef
from core.models import StrictBaseModel
from core.types import JsonObject

CLIENT_TOOL_RESULTS_MEDIA_TYPE = "application/vnd.platform.client-tool-results+json"

# Синтетические результаты для локальных вызовов, чей батч не был исполнен клиентом:
# LLM обязана видеть tool_result на каждый tool_call припаркованной волны.
CLIENT_TOOL_USER_CANCELLED_CONTENT = (
    "[cancelled] Выполнение на компьютере пользователя отменено: "
    "пользователь продолжил диалог текстом вместо ожидания локальных инструментов."
)
CLIENT_TOOL_SUPERSEDED_CONTENT = (
    "[cancelled] Локальный вызов не выполнен: волна прервана другим прерыванием (HITL). "
    "Если действие всё ещё нужно — вызови инструмент снова."
)


class ClientToolCallSpec(StrictBaseModel):
    """Один вызов локального инструмента, который клиент исполняет на своей машине."""

    tool_call_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    arguments: JsonObject = Field(default_factory=dict)
    node_id: str = Field(
        ...,
        min_length=1,
        description="LLM-нода, инициировавшая вызов; клиент показывает её в индикаторе исполнения",
    )


class ClientToolResultItem(StrictBaseModel):
    """Результат одного вызова: текст для LLM и файлы, поднятые клиентом в платформу."""

    tool_call_id: str = Field(..., min_length=1)
    content: str = Field(
        ...,
        description="Текст результата для LLM; при is_error — понятное описание ошибки/отказа",
    )
    is_error: bool = False
    files: list[FileRef] = Field(
        default_factory=list,
        description="Файлы, которые клиент поднял в платформенный Files API (local_upload_file)",
    )


class ClientToolResultsMessage(StrictBaseModel):
    """Payload входящего Part ``application/vnd.platform.client-tool-results+json``."""

    results: list[ClientToolResultItem] = Field(..., min_length=1)


def client_tool_results_from_message(message: Message) -> ClientToolResultsMessage | None:
    """Единственный ``data`` Part с mediaType client-tool-results; текстовый ход возвращает None."""
    envelope_parts = [
        part
        for part in message.parts
        if part_has_data(part) and part.media_type == CLIENT_TOOL_RESULTS_MEDIA_TYPE
    ]
    if not envelope_parts:
        return None
    if len(envelope_parts) > 1:
        raise ValueError("client-tool-results message must contain exactly one results Part")
    if any(part_has_text(part) and part.text.strip() != "" for part in message.parts):
        raise ValueError("client-tool-results message cannot combine results and text Parts")
    parsed = ClientToolResultsMessage.model_validate(get_part_data(envelope_parts[0]))
    seen_ids: set[str] = set()
    for item in parsed.results:
        if item.tool_call_id in seen_ids:
            raise ValueError(
                f"client-tool-results: duplicate result for tool_call_id {item.tool_call_id!r}"
            )
        seen_ids.add(item.tool_call_id)
    return parsed


__all__ = [
    "CLIENT_TOOL_RESULTS_MEDIA_TYPE",
    "CLIENT_TOOL_SUPERSEDED_CONTENT",
    "CLIENT_TOOL_USER_CANCELLED_CONTENT",
    "ClientToolCallSpec",
    "ClientToolResultItem",
    "ClientToolResultsMessage",
    "client_tool_results_from_message",
]
