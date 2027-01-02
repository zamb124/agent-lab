"""Модели каналов (Channel) для Sync API."""

from __future__ import annotations

from enum import Enum
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from apps.sync.models.common import UserBrief
from core.utils.time import Instant

ChannelMemberRole = Literal["owner", "admin", "member"]


def _validate_avatar_url(v: str | None) -> str | None:
    if v is not None and not v.startswith("/"):
        raise ValueError("avatar_url must be a relative platform URL (starts with /)")
    return v


class ChannelType(str, Enum):
    """Тип канала."""

    DIRECT = "direct"
    GROUP = "group"
    TOPIC = "topic"
    CALENDAR_MEETING = "calendar_meeting"
    SUPPORT = "support"


class ChannelRead(BaseModel):
    """Канал или чат (единая сущность)."""

    active_call_id: str | None = Field(default=None, description="Открытый звонок, доступный адресату списка.")
    channel_id: str = Field(description="Идентификатор канала.")
    namespace: str = Field(
        description="Платформенный namespace, в котором живёт канал (имя записи Namespace).",
    )
    type: ChannelType = Field(description="Тип канала.")
    name: str | None = Field(
        default=None,
        description="Имя канала (для topic обязательно).",
    )
    is_private: bool = Field(
        description="Флаг приватности канала (доступ только по приглашению).",
    )
    created_at: Instant = Field(description="Время создания канала.")
    created_by_user_id: str = Field(description="Создатель канала.")
    pinned_message_ids: list[str] = Field(
        default_factory=list,
        description="Упорядоченный список закреплённых сообщений (message_id).",
    )
    peer: UserBrief | None = Field(
        default=None,
        description="Собеседник в direct (участник, отличный от текущего пользователя).",
    )
    avatar_url: str | None = Field(
        default=None,
        description="URL аватара канала (topic/group).",
    )
    unread_count: int = Field(
        default=0,
        description="Число непрочитанных сообщений в основной ленте (не треды).",
    )
    mention_unread_count: int = Field(
        default=0,
        description="Непрочитанные сообщения основной ленты, где текущего пользователя упомянули.",
    )
    last_message_id: str | None = Field(
        default=None,
        description="Последнее сообщение основной ленты для сверки повторных событий.",
    )
    last_message_preview: str | None = Field(
        default=None,
        description="Краткий текст последнего сообщения основной ленты.",
    )
    last_message_at: Instant | None = Field(
        default=None,
        description="Время последнего сообщения основной ленты.",
    )
    last_read_at: Instant | None = None
    last_read_message_id: str | None = None
    peer_last_read_message_id: str | None = None
    peer_last_read_at: Instant | None = Field(
        default=None,
        description="Время, до которого собеседник прочитал основную ленту (только для direct).",
    )
    notifications_muted: bool = Field(
        default=False,
        description="Уведомления о новых сообщениях отключены для текущего пользователя в этом канале.",
    )
    transcribe_voice_messages: bool = Field(
        default=False,
        description="Автоматически ставить в очередь STT для входящих голосовых сообщений.",
    )
    speech_to_chat_enabled: bool = Field(
        default=False,
        description="Речь участников звонка в ленту (серверный LiveKit egress по микрофону).",
    )
    company_id: str = Field(
        default="",
        description="Tenant-владелец канала: компания, в чьём контуре живут данные канала.",
    )
    support_requester_id: str | None = Field(
        default=None, description="Автор личного канала. Общий канал не имеет единственного автора."
    )
    support_requester_name: str | None = Field(default=None, description="Имя автора личной переписки.")
    owner_company_name: str | None = Field(
        default=None,
        description="Имя компании-владельца канала (для бейджа внешних чатов).",
    )
    owner_company_subdomain: str | None = Field(
        default=None, description="Поддомен компании из платформенного справочника."
    )


class ChannelCreate(BaseModel):
    """Параметры для создания канала/чата."""

    namespace: str | None = Field(
        default=None,
        description=(
            "Платформенный namespace (имя записи Namespace). "
            "Для topic обязателен; для direct/calendar_meeting если опущен — "
            "используется 'default'."
        ),
    )
    type: ChannelType = Field(description="Тип создаваемого канала.")
    name: str | None = Field(
        default=None,
        description="Имя канала (для topic обязательно).",
    )
    is_private: bool = Field(
        default=False,
        description="Создавать приватный канал.",
    )
    member_ids: list[str] | None = Field(
        default=None,
        description="Начальный список участников (актуально для direct/group).",
    )
    transcribe_voice_messages: bool | None = Field(
        default=None,
        description=(
            "Если задано — оверрайд над дефолтом из Namespace.sync_settings. "
            "Иначе берётся `Namespace.sync_settings.transcribe_voice_messages` или false."
        ),
    )
    speech_to_chat_enabled: bool | None = Field(
        default=None,
        description=(
            "Если задано — оверрайд над дефолтом из Namespace.sync_settings. "
            "Иначе берётся `Namespace.sync_settings.speech_to_chat_enabled` или false."
        ),
    )

    @model_validator(mode="after")
    def validate_topic(self) -> Self:
        if self.type == ChannelType.TOPIC:
            if not self.namespace or not self.namespace.strip():
                raise ValueError("topic requires namespace")
            if not self.name or not self.name.strip():
                raise ValueError("topic requires name")
        return self


class ChannelUpdate(BaseModel):
    """Обновление настроек канала."""

    expected_name: str | None = Field(default=None, description="Имя, которое пользователь видит перед возвратом.")

    name: str | None = Field(default=None, description="Новое имя канала.")
    is_private: bool | None = Field(default=None, description="Новый флаг приватности.")
    avatar_url: str | None = Field(default=None, description="URL аватара или null для сброса.")

    @field_validator("avatar_url")
    @classmethod
    def avatar_url_must_be_relative(cls, v: str | None) -> str | None:
        return _validate_avatar_url(v)

    transcribe_voice_messages: bool | None = Field(
        default=None,
        description="Авто-транскрипция голосовых сообщений в канале.",
    )
    speech_to_chat_enabled: bool | None = Field(
        default=None,
        description="Речь звонка в ленту через LiveKit egress.",
    )


class ChannelMemberRead(BaseModel):
    """Участник канала."""

    user_id: str = Field(description="Идентификатор пользователя.")
    role: ChannelMemberRole = Field(description="Роль пользователя в канале.")


class ChannelMemberAdd(BaseModel):
    """Добавление участника в канал."""

    user_id: str = Field(description="Идентификатор пользователя.")
    role: ChannelMemberRole = Field(
        default="member",
        description="Роль участника (по умолчанию member).",
    )


class ChannelNotificationSettingsUpdate(BaseModel):
    """Настройки уведомлений текущего пользователя в канале."""

    notifications_muted: bool = Field(
        description="Не отправлять платформенные уведомления о новых сообщениях в этом канале.",
    )



class ChannelsNotificationSettingsUpdatePayload(ChannelNotificationSettingsUpdate):
    channel_id: str = Field(min_length=1)
