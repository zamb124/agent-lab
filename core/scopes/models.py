"""Канонический триумвират скоупов платформы: user / agent / session.

Единый стандарт видимости артефактов исполнения (память, секреты, файлы):

- ``ScopeDimension`` — ортогональное измерение владения артефактом.
- ``ScopeContext`` — единственный источник скоуп-измерений исполнения: кто исполняет,
  кто собеседник, какой flow, какая сессия.
- ``ArtifactScope`` — штамп скоупа на артефакте при записи.
- ``scope_visible`` — единая pure-функция правил фильтрации при чтении.

Модель материализации: контейнер несёт agent/user affinity (банк памяти агента,
personal namespace юзера), штампы — фильтрацию внутри контейнера (session).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from core.models import StrictBaseModel


class ScopeDimension(StrEnum):
    """Измерение владения артефактом исполнения."""

    USER = "user"
    """Видно/принадлежит конкретному человеку сквозь все его сессии."""

    AGENT = "agent"
    """Видно когда работает этот flow, любому собеседнику. Flow = агент всегда,
    независимо от employee-режима."""

    SESSION = "session"
    """Видно только в рамках одной сессии исполнения."""


class ScopeContext(StrictBaseModel):
    """Скоуп-измерения исполнения — единственный источник для всех доменов платформы.

    Собирается в единой точке резолва identity исполнения (flows:
    ``ResolvedExecutionIdentity``) и протаскивается в доменные read/write пути.
    """

    company_id: str
    executor_user_id: str = Field(
        ..., description="Кто исполняет: flow-сотрудник или человек-инициатор"
    )
    initiator_user_id: str | None = Field(
        default=None,
        description="Человек-собеседник, запустивший run; None для cron/A2A без человека",
    )
    flow_id: str | None = Field(
        default=None, description="Агент-измерение: flow, чьим исполнением является контекст"
    )
    session_id: str | None = Field(
        default=None, description="Сессия-измерение: session_id текущего исполнения"
    )


class ArtifactScope(StrictBaseModel):
    """Штамп скоупа на артефакте при записи.

    ``scope`` обязателен — Zero-Guess: артефакт без скоупа не существует в новом коде.
    Артефакты, записанные до введения триумвирата, семантически agent-scope по
    placement — они живут в контейнере агента и не несут session-фильтрации; это
    правило канона, а не runtime-фолбек.
    """

    scope: ScopeDimension
    subject_user_id: str | None = Field(
        default=None,
        description="user-scope: человек, чьим измерением владеет артефакт",
    )
    session_id: str | None = Field(
        default=None,
        description="session-scope: сессия, внутри которой виден артефакт",
    )
    flow_id: str | None = Field(
        default=None,
        description="Агент-измерение записи: flow, породивший артефакт",
    )


def scope_visible(artifact: ArtifactScope, context: ScopeContext) -> bool:
    """Единое правило видимости артефакта в контексте исполнения.

    Pure-функция — без хранилища и IO; домены применяют её в read-фильтрах.

    - agent: виден любому исполнению компании (контейнер уже несёт agent-affinity);
    - user: виден, когда субъект артефакта — текущий собеседник;
    - session: виден только внутри той же сессии. Без session_id в контексте
      session-артефакты не видны никогда — честное отсутствие, не деградация.
    """
    if artifact.scope == ScopeDimension.AGENT:
        return True
    if artifact.scope == ScopeDimension.USER:
        return (
            artifact.subject_user_id is not None
            and context.initiator_user_id is not None
            and artifact.subject_user_id == context.initiator_user_id
        )
    if artifact.scope == ScopeDimension.SESSION:
        return (
            artifact.session_id is not None
            and context.session_id is not None
            and artifact.session_id == context.session_id
        )
    raise ValueError(f"unknown scope dimension: {artifact.scope}")


__all__ = [
    "ArtifactScope",
    "ScopeContext",
    "ScopeDimension",
    "scope_visible",
]
