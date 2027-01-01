"""
Модели контекста без зависимостей от конкретных сервисов.
"""

from __future__ import annotations

from typing import ClassVar

from pydantic import ConfigDict, Field

from core.customers.ref import CustomerRef
from core.models.base import StrictBaseModel
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.types import JsonObject, require_json_object
from core.utils.time import Instant, format_instant, utcnow


class EmbedExecution(StrictBaseModel):
    """Public conversation authority forwarded in a signed scheduled turn."""

    embed_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    issuer: str = Field(min_length=1)
    company_id: str = Field(min_length=1)
    visitor_id: str = Field(min_length=1)
    flow_id: str = Field(min_length=1)
    branch_id: str = Field(min_length=1)
    revision: Instant
    expires_at: Instant


class Context(StrictBaseModel):
    """Глобальный контекст запроса с изолированными сервисами"""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        use_enum_values=False,
        str_strip_whitespace=True,
        validate_default=True,
        arbitrary_types_allowed=True,
    )

    issued_at: Instant = Field(default_factory=utcnow, title="Время выдачи контекста исполнения")
    user: User = Field(
        title="Пользователь",
        description="Пользователь выполняющий запрос",
    )
    host: str = Field(
        default="",
        title="Хост",
        description="Заголовок Host из запроса (для построения URL)",
    )
    session_id: str | None = Field(
        default=None,
        title="ID сессии",
        description="Идентификатор сессии",
    )
    channel: str = Field(
        default="unknown",
        title="Канал",
        description="Канал откуда поступил запрос (a2a, telegram, webhook, email, sms)",
    )
    flow_id: str | None = Field(
        default=None,
        title="ID агента",
        description="ID текущего агента",
    )
    active_company: Company | None = Field(
        default=None,
        title="Активная компания",
        description="Текущая активная компания пользователя",
    )
    customer: CustomerRef | None = Field(
        default=None,
        title="Покупатель",
        description="Авторизованный покупатель витрины (TokenType.CUSTOMER, customers.mdc)",
    )
    user_companies: list[Company] = Field(
        default_factory=list,
        title="Компании пользователя",
        description="Все доступные компании пользователя",
    )
    active_namespace: str = Field(
        default="default",
        title="Активный namespace",
        description="Имя активного namespace (без префикса company_id)",
    )
    metadata: JsonObject = Field(
        default_factory=dict,
        title="Метаданные",
        description="Дополнительные метаданные контекста",
    )
    language: Language = Field(
        default=Language.RU,
        title="Язык пользователя",
        description="Предпочитаемый язык интерфейса пользователя",
    )
    flow_config: JsonObject | None = Field(
        default=None,
        title="Конфигурация агента",
        description="FlowConfig для текущего запроса",
    )
    state: JsonObject | None = Field(
        default=None,
        title="Runtime-состояние",
        description="Текущее runtime-состояние выполнения; не сериализуется между процессами.",
        exclude=True,
    )
    auth_token: str | None = Field(
        default=None,
        title="JWT токен",
        description="JWT токен для межсервисной авторизации",
        exclude=True,
    )
    trace_id: str | None = Field(
        default=None,
        title="Trace ID",
        description="Идентификатор трассировки для межсервисного взаимодействия (формат: service:uuid)",
    )

    @property
    def public_embed(self) -> EmbedExecution | None:
        raw = self.metadata.get("public_embed")
        return EmbedExecution.model_validate(raw) if raw is not None else None

    @property
    def visitor_scope(self) -> EmbedExecution | None:
        scope = self.public_embed
        return scope if scope is not None and scope.visitor_id == self.user.user_id else None

    def to_dict(self) -> JsonObject:
        """
        Сериализует Context в dict для передачи через TaskIQ.

        Возвращает:
            Словарь с данными контекста
        """
        return require_json_object(
            {
                "issued_at": format_instant(self.issued_at),
                "user": require_json_object(self.user.model_dump(mode="json"), "Context.user"),
                "active_company": (
                    require_json_object(
                        self.active_company.model_dump(mode="json"),
                        "Context.active_company",
                    )
                    if self.active_company
                    else None
                ),
                "user_companies": [
                    require_json_object(
                        company.model_dump(mode="json"),
                        "Context.user_companies[]",
                    )
                    for company in self.user_companies
                ],
                "customer": (
                    require_json_object(
                        self.customer.model_dump(mode="json"),
                        "Context.customer",
                    )
                    if self.customer
                    else None
                ),
                "session_id": self.session_id,
                "channel": self.channel,
                "flow_id": self.flow_id,
                "host": self.host,
                "metadata": self.metadata,
                "language": self.language.value,
                "trace_id": self.trace_id,
                "active_namespace": self.active_namespace,
                "auth_token": self.auth_token,
            },
            "Context",
        )

    @classmethod
    def from_dict(cls, data: JsonObject) -> "Context":
        """
        Восстанавливает Context из dict (после передачи через TaskIQ).

        Аргументы:
            data: словарь с данными контекста

        Возвращает:
            Восстановленный Context
        """
        if data.get("user") is None:
            raise ValueError("Context.user is required")
        if not data.get("issued_at"):
            raise ValueError("Context.issued_at is required for saved work")
        return cls.model_validate(data)
