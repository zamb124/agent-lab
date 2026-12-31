"""Участники компании для Sync UI (личные чаты)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.utils.time import InstantText


class CompanyMemberRead(BaseModel):
    """Краткие данные участника активной компании."""

    user_id: str = Field(description="Идентификатор пользователя.")
    name: str = Field(description="Отображаемое имя.")
    roles: list[str] = Field(description="Роли в компании.")
    is_flow_employee: bool = Field(default=False, description="Сотрудник на базе Flow.")
    avatar_url: str | None = Field(default=None, description="URL аватара.")
    is_online: bool = Field(description="Подключение к Centrifugo (presence_stats user channel).")
    last_seen_at: InstantText | None = Field(
        default=None,
        description="ISO-время последнего наблюдения online при GET /company/members (Redis, если офлайн).",
    )
