"""Общие Pydantic-модели для Sync API."""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.utils.time import Instant


class TimestampedModel(BaseModel):
    """Базовая модель с временными метками."""

    created_at: Instant = Field(description="Время создания.")
    updated_at: Instant | None = Field(
        default=None,
        description="Время последнего обновления.",
    )


class UserBrief(BaseModel):
    """Краткая информация о пользователе (общая для всей платформы)."""

    user_id: str = Field(description="Идентификатор пользователя.")
    display_name: str = Field(description="Отображаемое имя.")
    is_flow_employee: bool = Field(default=False, description="Сотрудник на базе Flow.")
    avatar_url: str | None = Field(
        default=None,
        description="URL аватара пользователя.",
    )
