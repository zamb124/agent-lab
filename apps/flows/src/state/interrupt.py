"""
Типизированные данные прерывания (HITL): StrEnum, discriminated union, системный конверт.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter, model_validator

from core.a2a.client_tools import ClientToolCallSpec
from core.clients.llm.messages import LLMToolCall
from core.models import StrictBaseModel
from core.types import JsonObject, JsonValue


class InterruptKind(StrEnum):
    USER_MESSAGE = "user_message"
    OPERATOR_TASK = "operator_task"
    OAUTH_REQUIRED = "oauth_required"
    HANDOFF = "handoff"
    CLIENT_TOOLS = "client_tools"


class HandoffMode(StrEnum):
    SINGLE_REPLY = "single_reply"
    TAKEOVER = "takeover"


class UserMessageInterrupt(StrictBaseModel):
    """Запрос ввода у пользователя в чате (аналог ask_user)."""

    kind: Literal[InterruptKind.USER_MESSAGE] = InterruptKind.USER_MESSAGE
    question: str = Field(..., min_length=1)


class OperatorTaskInterrupt(StrictBaseModel):
    """Пауза до действия оператора; в чате пользователю показывается question (статусная строка)."""

    kind: Literal[InterruptKind.OPERATOR_TASK] = InterruptKind.OPERATOR_TASK
    question: str = Field(
        ...,
        min_length=1,
        description="Текст для UI конечного пользователя (без внутренних деталей задачи)",
    )
    task_title: str = Field(..., min_length=1)
    assignee_queue: str = Field(..., min_length=1)
    handoff_mode: HandoffMode = Field(
        default=HandoffMode.SINGLE_REPLY,
        description="single_reply — один ответ оператора; takeover — полный перехват диалога",
    )
    work_item_id: str | None = Field(
        default=None,
        description="ID WorkItem операторской задачи (для user-reply в takeover)",
    )
    handoff_command_id: str = Field(..., min_length=1)
    execution_branch_id: str = Field(..., min_length=1)
    node_schedule_sequence: int = Field(..., ge=1)
    node_id: str = Field(..., min_length=1)
    tool_call_id: str | None = Field(default=None, min_length=1)


class OAuthInterrupt(StrictBaseModel):
    """Пауза до завершения OAuth-авторизации пользователя во внешнем сервисе."""

    kind: Literal[InterruptKind.OAUTH_REQUIRED] = InterruptKind.OAUTH_REQUIRED
    question: str = Field(..., min_length=1)
    auth_url: str = Field(..., min_length=1)
    provider: str = Field(..., min_length=1)
    service: str = Field(..., min_length=1)


class HandoffInterrupt(StrictBaseModel):
    """Передача управления дочернему flow — родитель suspended до handback."""

    kind: Literal[InterruptKind.HANDOFF] = InterruptKind.HANDOFF
    question: str = Field(..., min_length=1, description="Текст для UI конечного пользователя")
    target_kind: Literal["internal", "external"] = Field(
        default="internal",
        description="internal — flow платформы; external — federated A2A handoff (ownership transfer)",
    )
    target_flow_id: str = Field(..., min_length=1)
    target_branch_id: str = Field(default="default", min_length=1)
    target_name: str = Field(..., min_length=1, description="Имя целевого flow для UI")
    remote_flow_id: str | None = Field(
        default=None,
        min_length=1,
        description="ID remote_flow из registry для target_kind=external",
    )
    variables: JsonObject = Field(
        default_factory=dict,
        description="Переменные, ЯВНО передаваемые дочернему flow",
    )
    handoff_context_resource_key: str | None = Field(
        default=None,
        min_length=1,
        description="Opt-in HandoffContextResource для shared context policy",
    )
    reason: str | None = Field(default=None, description="Почему произошёл handoff")
    depth: int = Field(default=0, ge=0, description="Глубина handoff-цепочки для UI")


class ClientToolsInterrupt(StrictBaseModel):
    """Пауза до исполнения локальных инструментов клиентским мостом (desktop companion).

    Вся параллельная волна ``local_*`` вызовов паркуется одним батчем: клиент
    исполняет каждый ``calls`` элемент на своей машине и возвращает результаты
    одним сообщением ``application/vnd.platform.client-tool-results+json``.
    """

    kind: Literal[InterruptKind.CLIENT_TOOLS] = InterruptKind.CLIENT_TOOLS
    question: str = Field(..., min_length=1, description="Текст для UI конечного пользователя")
    calls: list[ClientToolCallSpec] = Field(..., min_length=1)

    @model_validator(mode="after")
    def one_executor(self) -> ClientToolsInterrupt:
        if any(call.requires_device != self.requires_device for call in self.calls):
            raise ValueError("client tools require one executor per wave")
        return self

    @property
    def requires_device(self) -> bool:
        return self.calls[0].requires_device


InterruptBody = Annotated[
    UserMessageInterrupt
    | OperatorTaskInterrupt
    | OAuthInterrupt
    | HandoffInterrupt
    | ClientToolsInterrupt,
    Field(discriminator="kind"),
]

_INTERRUPT_BODY_ADAPTER: TypeAdapter[InterruptBody] = TypeAdapter(InterruptBody)


class InterruptSystemContext(StrictBaseModel):
    """Служебные поля прерывания (путь, task_id, tool_call)."""

    tool_call: LLMToolCall | None = None
    path: list[JsonObject] = Field(default_factory=list)
    task_id: str | None = None
    context_id: str | None = None


def parse_interrupt_body_from_external_dict(raw: JsonObject) -> InterruptBody:
    """
    Разбор тела interrupt с внешнего API или inline-ответа tool.
    Внешний interrupt обязан быть типизированным discriminated union.
    """
    if "kind" not in raw:
        raise ValueError("interrupt.kind is required")
    return _INTERRUPT_BODY_ADAPTER.validate_python(raw)


def interrupt_body_public_question(body: InterruptBody) -> str:
    """Текст для A2A message / пуша / InterruptData.question."""
    if isinstance(body, UserMessageInterrupt):
        return body.question
    if isinstance(body, OperatorTaskInterrupt):
        return body.question
    return body.question


class InterruptData(StrictBaseModel):
    """Корневая модель прерывания в ExecutionState."""

    body: InterruptBody
    system: InterruptSystemContext = Field(default_factory=InterruptSystemContext)
    correlation_id: UUID | None = None

    @property
    def question(self) -> str:
        return interrupt_body_public_question(self.body)

    @model_validator(mode="before")
    @classmethod
    def _validate_interrupt_envelope(
        cls,
        data: JsonValue | InterruptData,
    ) -> JsonObject | InterruptData:
        if isinstance(data, InterruptData):
            return data
        if not isinstance(data, dict):
            raise ValueError(f"InterruptData: expected dict, got {type(data)}")
        if "body" not in data or "system" not in data:
            raise ValueError("InterruptData requires body and system")
        return data


__all__ = [
    "InterruptKind",
    "HandoffMode",
    "UserMessageInterrupt",
    "OperatorTaskInterrupt",
    "OAuthInterrupt",
    "HandoffInterrupt",
    "ClientToolsInterrupt",
    "InterruptBody",
    "InterruptSystemContext",
    "InterruptData",
    "interrupt_body_public_question",
    "parse_interrupt_body_from_external_dict",
]
