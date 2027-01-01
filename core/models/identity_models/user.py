"""Таблица идентичности."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import atomic, execute_raw
from oxyde.exceptions import UniqueViolationError
from pydantic import ConfigDict, Field

from core.models.identity_models.contracts import (
    UserStatus,
)
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.utils.time import utcnow


class User(PlatformModel):
    """Пользователь. Глобальная таблица ``users`` в ``platform_shared``."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True
    model_config: ClassVar[ConfigDict] = ConfigDict(json_schema_extra={"storage_prefix": "user"})

    user_id: str = DbField(
        db_pk=True,
        title="ID пользователя",
        description="Уникальный ID пользователя в системе",
        json_schema_extra={"readonly": True},
    )

    class Meta:
        is_table: bool = True
        table_name: str = "users"

    name: str = DbField(
        title="Имя",
        description="Отображаемое имя; при сохранении ФИО может выставляться из имени и фамилии",
        max_length=200,
        json_schema_extra={"placeholder": "Иван Иванов"},
    )
    first_name: str | None = Field(
        default=None,
        title="Имя",
        description="Имя для профиля и сопоставления на графе",
        max_length=100,
    )
    last_name: str | None = Field(
        default=None,
        title="Фамилия",
        description="Фамилия для профиля и сопоставления на графе",
        max_length=100,
    )
    status: UserStatus = Field(
        default=UserStatus.ACTIVE,
        title="Статус",
        description="Статус пользователя",
        json_schema_extra={
            "groups": {"admin": {"editable_in_table": True}, "user": {"readonly": True}}
        },
    )
    groups: list[str] = Field(
        default_factory=lambda: ["user"],
        title="Группы",
        description="Группы пользователя (admin, user, bot_editor, guest)",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    companies: dict[str, list[str]] = Field(
        default_factory=dict,
        title="Компании и роли",
        description="company_id -> [role1, role2]",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    active_company_id: str = Field(
        default="",
        title="Активная компания",
        description="ID текущей активной компании",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    emails: list[str] = Field(
        default_factory=list, title="Email адреса", description="Список email адресов пользователя"
    )

    @property
    def email(self) -> str:
        """Первый email для JWT и вызовов, где ожидается одна строка."""
        if not self.emails:
            return ""
        return self.emails[0]

    phones: list[str] = Field(
        default_factory=list, title="Телефоны", description="Список телефонных номеров"
    )
    messengers: dict[str, str] = Field(
        default_factory=dict,
        title="Мессенджеры",
        description="Контакты в мессенджерах: {telegram: @username, whatsapp: +123, slack: U12345}",
    )
    avatar_url: str | None = Field(
        default=None, title="Аватар", description="URL аватара пользователя"
    )
    bio: str | None = Field(
        default=None,
        title="О себе",
        description="Биография пользователя для ИИ и интерфейса",
        max_length=4000,
    )
    ui_preferences: JsonObject = Field(
        default_factory=dict, title="UI настройки", description="Настройки интерфейса пользователя"
    )
    attributes: JsonObject = Field(
        default_factory=dict,
        title="Атрибуты",
        description="Дополнительные service-specific данные",
    )
    password_hash: str | None = Field(
        default=None,
        title="Хеш пароля",
        description="Bcrypt-хеш; используется только для демо-учётки (auth.demo), не для OAuth",
        json_schema_extra={"groups": {"admin": {"hidden": True}, "user": {"hidden": True}}},
    )
    created_at: datetime = instant_field(
        default_factory=utcnow,
        title="Создан",
        description="Время создания пользователя",
        json_schema_extra={"readonly": True},
    )
    updated_at: datetime = instant_field(
        default_factory=utcnow,
        title="Обновлен",
        description="Время последнего обновления",
        json_schema_extra={"readonly": True},
    )

    def as_public_visitor(self, company_id: str) -> Self:
        """Request-local projection for the published agent. Never persisted."""
        return self.model_copy(update={
            "groups": ["guest"], "companies": {company_id: ["guest"]}, "active_company_id": company_id,
        })

    @classmethod
    async def lock_embed_visitor(cls, user_id: str, session_id: str) -> bool:
        user = await cls.objects.filter(user_id=user_id).for_share().get_or_none()
        if user is None or user.status != UserStatus.ACTIVE:
            return False
        if user.attributes.get("kind") == "embed_session_guest":
            return user.attributes.get("embed_session_id") == session_id
        return user.attributes.get("runtime_identity") is not True

    @classmethod
    async def exists_by_id(cls, user_id: str) -> bool:
        """Check that the principal still exists without loading their profile."""
        return await cls.objects.filter(user_id=cls._require_id(user_id)).exists()

    @classmethod
    async def for_membership_update(cls, user: Self, *, create: bool) -> Self:
        """Lock the current roster in the caller's shared transaction, including first bootstrap."""
        query = cls.objects.filter(user_id=user.user_id).for_update()
        current = await query.get_or_none()
        if current is not None:
            return current
        if not create:
            raise ValueError(f"User {user.user_id} not found")
        # Two first-time company initializations may create the system actor together.
        try:
            async with atomic(using="shared"):
                return await cls.objects.create(instance=user.model_copy(deep=True))
        except UniqueViolationError:
            current = await query.get_or_none()
            if current is None:
                raise
            return current

    @classmethod
    async def find_first_by_user_id_for_email_ci(cls, email: str) -> User | None:
        """Первая строка list_containing_email_ci_by_user_id_asc. Нет строк — None."""
        matches = await cls.list_containing_email_ci_by_user_id_asc(email)
        if not matches:
            return None
        return matches[0]

    @classmethod
    async def list_containing_email_ci_by_user_id_asc(cls, email: str) -> list[User]:
        """Пользователи, у которых emails содержит адрес без учёта регистра. ORDER BY user_id ASC. Предела нет."""
        norm = email.strip().lower()
        if not norm:
            raise ValueError("search email cannot be empty")
        table = cls.get_table_name()
        rows = await execute_raw(
            f"""
            SELECT row_to_json({table}) AS item
            FROM {table}
            WHERE EXISTS (
                SELECT 1 FROM unnest(emails) AS email
                WHERE lower(email) = $1
            )
            ORDER BY user_id
            """,
            [norm],
            using="shared",
        )
        return [_user_from_row(row) for row in rows]

    @classmethod
    async def list_matching_query_by_user_id_asc(cls, query: str, limit: int = 20) -> list[User]:
        """Пользователи, у которых name или emails содержит подстроку без учёта регистра. ORDER BY user_id ASC, не больше limit. limit по умолчанию 20."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        table = cls.get_table_name()
        pattern = _like_contains(query)
        rows = await execute_raw(
            f"""
            SELECT row_to_json({table}) AS item
            FROM {table}
            WHERE name ILIKE $1 ESCAPE '\\'
               OR EXISTS (
                    SELECT 1 FROM unnest(emails) AS email
                    WHERE email ILIKE $1 ESCAPE '\\'
               )
            ORDER BY user_id
            LIMIT $2
            """,
            [pattern, limit],
            using="shared",
        )
        return [_user_from_row(row) for row in rows]

def _like_contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"

def _user_from_row(row: JsonValue) -> User:
    parsed = require_json_object(row, "user")
    raw_item = parsed["item"] if "item" in parsed else parsed
    if isinstance(raw_item, str):
        payload = parse_json_object(raw_item, "user")
    else:
        payload = require_json_object(raw_item, "user")
    return User.model_validate(payload)
