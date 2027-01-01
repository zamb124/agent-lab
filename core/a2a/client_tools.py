"""Проводной контракт client-tool-results: исполнение локальных инструментов клиентом.

Клиент (Linnex Agent: окно и IDE-агент) выполняет инструменты ``local_*`` на машине
пользователя, пока ReAct-цикл припаркован серверным ``ClientToolsInterrupt``. Вверх
(client → agent) идёт обычное Message с единственным ``data`` Part
``application/vnd.platform.client-tool-results+json`` — батч результатов на все
вызовы припаркованной волны.

Клиент сообщает типизированный исход вызова; текст, который увидит LLM, пишет только
сервер (``client_tool_result_content``).
"""

from __future__ import annotations

from enum import StrEnum
from operator import is_none

from a2a.types import Message
from pydantic import Field, field_validator, model_validator

from core.a2a.codec import get_part_data, part_has_data, part_has_text
from core.files.file_ref import FileRef
from core.models import StrictBaseModel
from core.types import JsonObject, require_json_object

CLIENT_TOOL_RESULTS_MEDIA_TYPE = "application/vnd.platform.client-tool-results+json"

# Origin окна Linnex Agent (Tauri): macOS и Linux — tauri://localhost, Windows — http://tauri.localhost.
# Чат окна ходит в A2A flows из webview, поэтому CORS flows обязан их принимать.
LINNEX_AGENT_WEBVIEW_ORIGINS: tuple[str, ...] = ("tauri://localhost", "http://tauri.localhost")

CLIENT_TOOL_REJECTED_CONTENT = (
    "[rejected] Пользователь отклонил выполнение действия на своём компьютере. "
    "Не повторяй вызов без явной просьбы пользователя."
)
CLIENT_TOOL_CANCELLED_CONTENT = (
    "[cancelled] Выполнение на компьютере пользователя прервано до завершения."
)
# Синтетические результаты для вызовов, чей батч клиент не прислал:
# LLM обязана видеть tool_result на каждый tool_call припаркованной волны.
CLIENT_TOOL_USER_CANCELLED_CONTENT = (
    "[cancelled] Выполнение на компьютере пользователя отменено: "
    "пользователь продолжил диалог текстом вместо ожидания локальных инструментов."
)
CLIENT_TOOL_SUPERSEDED_CONTENT = (
    "[cancelled] Локальный вызов не выполнен: волна прервана другим прерыванием (HITL). "
    "Если действие всё ещё нужно — вызови инструмент снова."
)
# Fail-fast парковки: живого исполнителя (Linnex Desktop) у пользователя нет,
# волна не паркуется — модель сразу читает недоступность и отвечает пользователю.
CLIENT_TOOL_UNAVAILABLE_CONTENT = (
    "[unavailable] Linnex Desktop недоступен: ни одно устройство пользователя не на связи. "
    "Действие на компьютере пользователя не выполнено. Сообщи пользователю, что для локальных "
    "действий нужно запустить Linnex Desktop, и не повторяй вызов, пока пользователь не подтвердит."
)


class ClientToolOutcome(StrEnum):
    """Исход вызова на машине пользователя."""

    OK = "ok"
    ERROR = "error"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class ClientToolCallSpec(StrictBaseModel):
    """Один вызов локального инструмента, который клиент исполняет на своей машине."""

    tool_call_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    # Only desktop actions carry a binding. Browser and IDE tools own their execution context.
    workspace_revision: str | None = Field(
        default=None, min_length=1, max_length=36, exclude_if=is_none,
    )
    arguments: JsonObject = Field(default_factory=dict)
    node_id: str = Field(
        ...,
        min_length=1,
        description="LLM-нода, инициировавшая вызов; клиент показывает её в индикаторе исполнения",
    )

    @field_validator("arguments", mode="plain", json_schema_input_type=JsonObject)
    @classmethod
    def preserve_arguments(cls, value: JsonObject) -> JsonObject:
        # Аргументы могут содержать исходный код. Нормализация пробелов допустима только для ID.
        return require_json_object(value, "client_tool.arguments")

    @property
    def requires_device(self) -> bool:
        return self.name.startswith("local_")

    def for_executor(self, *, device_name: str | None, workspace_revision: str | None) -> "ClientToolCallSpec":
        """Only an unaddressed Web turn may bind to the folder on the receiving device."""
        if not self.requires_device:
            return self
        binding = "on_device" if device_name is None and workspace_revision is None else workspace_revision
        return self.model_copy(update={"workspace_revision": binding})


class ClientToolResultItem(StrictBaseModel):
    """Результат одного вызова: исход, вывод инструмента и файлы, поднятые клиентом в платформу."""

    tool_call_id: str = Field(..., min_length=1)
    outcome: ClientToolOutcome
    output: str = Field(
        default="",
        description="Вывод инструмента при ok, описание ошибки при error; пусто при rejected и cancelled",
    )
    files: list[FileRef] = Field(
        default_factory=list,
        description="Файлы, которые клиент поднял в платформенный Files API (local_upload_file)",
    )

    @model_validator(mode="after")
    def require_outcome_shape(self) -> ClientToolResultItem:
        if self.outcome == ClientToolOutcome.ERROR and self.output == "":
            raise ValueError("client tool result: error outcome requires output")
        if self.outcome in (ClientToolOutcome.REJECTED, ClientToolOutcome.CANCELLED) and self.output != "":
            raise ValueError(f"client tool result: {self.outcome} outcome carries no output")
        if self.files and self.outcome != ClientToolOutcome.OK:
            raise ValueError("client tool result: files require ok outcome")
        return self


class ClientToolLeasePayload(StrictBaseModel):
    """Каждый захват создаёт новый ID. Продление и освобождение используют тот же ID."""

    lease_id: str = Field(min_length=1, max_length=64, pattern=r"\S")
    task_id: str = Field(..., min_length=1)
    device_name: str = Field(..., min_length=1)


class ClientToolResultsMessage(StrictBaseModel):
    """Payload входящего Part ``application/vnd.platform.client-tool-results+json``."""

    lease: ClientToolLeasePayload | None = Field(default=None, description="Аренда для результатов Desktop. Для инструментов редактора отсутствует.")
    results: list[ClientToolResultItem] = Field(..., min_length=1)


def client_tool_result_content(item: ClientToolResultItem) -> str:
    """Текст tool_result для LLM по исходу вызова."""
    if item.outcome == ClientToolOutcome.OK:
        return item.output
    if item.outcome == ClientToolOutcome.ERROR:
        return f"[error] {item.output}"
    if item.outcome == ClientToolOutcome.REJECTED:
        return CLIENT_TOOL_REJECTED_CONTENT
    return CLIENT_TOOL_CANCELLED_CONTENT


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
    "CLIENT_TOOL_CANCELLED_CONTENT",
    "CLIENT_TOOL_REJECTED_CONTENT",
    "CLIENT_TOOL_RESULTS_MEDIA_TYPE",
    "CLIENT_TOOL_SUPERSEDED_CONTENT",
    "CLIENT_TOOL_UNAVAILABLE_CONTENT",
    "CLIENT_TOOL_USER_CANCELLED_CONTENT",
    "LINNEX_AGENT_WEBVIEW_ORIGINS",
    "ClientToolCallSpec",
    "ClientToolLeasePayload",
    "ClientToolOutcome",
    "ClientToolResultItem",
    "ClientToolResultsMessage",
    "client_tool_result_content",
    "client_tool_results_from_message",
]
