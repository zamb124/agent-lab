"""
Доменные модели wiki.

Верхнеуровневая сущность — платформенный `namespace`: страницы живут внутри
`(company_id, namespace)` и образуют дерево через `parent_page_id`. Страница
с `parent_page_id = None` играет роль раздела верхнего уровня; отдельной
сущности «коллекция» нет.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field

from apps.wiki.base_model import WikiBaseModel
from core.utils.time import Instant

WikiAccessMemberRelation = Literal["viewer", "editor"]


class WikiVisibility(StrEnum):
    """RAG-слой видимости, производный от `company_visible`.

    Определяет, в какой RAG-namespace попадает контент. Не PDP.
    """

    COMPANY = "company"
    RESTRICTED = "restricted"


class WikiLinkPermission(StrEnum):
    """Что позволяет публичная ссылка (token AuthN, не FGA)."""

    VIEWER = "viewer"
    EDITOR = "editor"


class WikiLinkTargetKind(StrEnum):
    """Куда указывает исходящая ссылка страницы."""

    WIKI_PAGE = "wiki_page"
    NETWORKLE_ENTITY = "networkle_entity"
    FILE = "file"
    WORK_ITEM = "work_item"
    SYNC_MESSAGE = "sync_message"
    URL = "url"


class WikiPageMember(WikiBaseModel):
    """Участник страницы (FGA viewer|editor)."""

    wiki_page_id: str = Field(..., min_length=1)
    user_id: str = Field(..., min_length=1)
    relation: WikiAccessMemberRelation = "viewer"
    created_at: Instant


class WikiPageSummary(WikiBaseModel):
    """Узел дерева и строка списка — без содержимого страницы."""

    wiki_page_id: str = Field(..., min_length=1)
    namespace: str = Field(..., min_length=1)
    parent_page_id: str | None = None
    root_page_id: str = Field(..., min_length=1)
    depth: int = Field(default=0, ge=0)
    position: int = 0
    title: str = ""
    icon: str = ""
    company_visible: bool = True
    is_published: bool = True
    is_template: bool = False
    is_start_page: bool = False
    has_children: bool = False
    updated_at: Instant
    last_edited_by_user_id: str = Field(..., min_length=1)

    @property
    def rag_visibility(self) -> WikiVisibility:
        if self.company_visible:
            return WikiVisibility.COMPANY
        return WikiVisibility.RESTRICTED


class WikiRevisionSummary(WikiBaseModel):
    """Строка истории версий без содержимого."""

    wiki_revision_id: str = Field(..., min_length=1)
    wiki_page_id: str = Field(..., min_length=1)
    title: str = ""
    author_user_id: str = Field(..., min_length=1)
    created_at: Instant


class WikiPageAccess(WikiBaseModel):
    """Полная картина доступа к странице для UI настроек."""

    wiki_page_id: str = Field(..., min_length=1)
    company_visible: bool
    inherited_from_page_id: str | None = None
    members: list[WikiPageMember] = Field(default_factory=list)
    link_enabled: bool = False
    link_permission: WikiLinkPermission = WikiLinkPermission.VIEWER
    link_url: str | None = None


class WikiSearchHit(WikiBaseModel):
    """Результат поиска — общий для лексического и семантического слоёв."""

    wiki_page_id: str = Field(..., min_length=1)
    namespace: str = Field(..., min_length=1)
    title: str = ""
    icon: str = ""
    snippet: str = ""
    heading_path: str = ""
    score: float = 0.0
    channel: str = "lexical"
    updated_at: Instant


class WikiBacklink(WikiBaseModel):
    """Обратная ссылка: какая страница ссылается на цель."""

    wiki_page_id: str = Field(..., min_length=1)
    namespace: str = Field(..., min_length=1)
    title: str = ""
    icon: str = ""
    target_kind: WikiLinkTargetKind
    target_id: str = Field(..., min_length=1)
    updated_at: Instant


__all__ = [
    "WikiAccessMemberRelation",
    "WikiBacklink",
    "WikiLinkPermission",
    "WikiLinkTargetKind",
    "WikiPageAccess",
    "WikiPageMember",
    "WikiPageSummary",
    "WikiRevisionSummary",
    "WikiSearchHit",
    "WikiVisibility",
]
