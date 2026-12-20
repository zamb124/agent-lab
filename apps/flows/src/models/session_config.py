"""
Модель SessionConfig - конфигурация сессии.
"""

from typing import ClassVar

from pydantic import ConfigDict, Field

from core.models import StrictBaseModel
from core.types import JsonObject
from core.utils.time import Instant, UTCInput

from .enums import SessionStatus


class SessionConfig(StrictBaseModel):
    """Конфигурация сессии"""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        json_schema_extra={"storage_prefix": "session"},
        use_enum_values=False,
    )

    session_id: str = Field(..., description="Уникальный идентификатор сессии")
    channel: str = Field(..., description="Канал (a2a, telegram, api)")
    user_id: str = Field(..., description="Идентификатор пользователя")
    flow_id: str = Field(..., description="Идентификатор агента")
    branch_id: str = Field(
        default="default",
        description="Ветка графа, которой принадлежит сессия (неизменяема)",
    )
    context_id: str | None = Field(default=None, description="ID контекста (извлекается из session_id)")
    status: SessionStatus = Field(default=SessionStatus.ACTIVE, description="Статус сессии")
    metadata: JsonObject = Field(default_factory=dict, description="Метаданные сессии")
    message_count: int = Field(default=0, description="Количество сообщений")
    first_message: str | None = Field(default=None, description="Первое сообщение пользователя")
    created_at: Instant | None = Field(default=None, description="Время создания")
    last_activity: Instant | None = Field(
        default=None, description="Время последней активности"
    )


class SessionListPayload(StrictBaseModel):
    user_id: str | None = None
    flow_id: str | None = None
    branch_id: str | None = None
    date_from: UTCInput | None = None
    date_to: UTCInput | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class SessionIdPayload(StrictBaseModel):
    session_id: str = Field(min_length=1)


class SessionDeletedResponse(StrictBaseModel):
    success: bool
    session_id: str
