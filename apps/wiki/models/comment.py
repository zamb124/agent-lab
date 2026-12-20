"""Таблица wiki."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index

from core.models.platform_model import PlatformModel, instant_field


class WikiComment(PlatformModel):
    """Комментарий к странице. Таблица ``wiki_comments``."""

    __database_alias__: ClassVar[str | None] = "wiki"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "wiki_comments"
        indexes: list[Index] = [
            Index(["company_id", "namespace", "wiki_page_id", "created_at"]),
        ]

    wiki_comment_id: str = DbField(db_pk=True, max_length=64)
    wiki_page_id: str = DbField(max_length=64)
    company_id: str = DbField(max_length=100)
    namespace: str = DbField(max_length=100)
    author_user_id: str = DbField(max_length=100)
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    parent_comment_id: str | None = DbField(default=None, max_length=64)
    body_markdown: str = DbField(default="", db_type="TEXT")
    anchor_text: str = DbField(default="", db_type="TEXT")
    resolved_at: datetime | None = instant_field(default=None)
    resolved_by_user_id: str | None = DbField(default=None, max_length=100)

    @classmethod
    async def list_for_page_by_created_at_asc(
        cls,
        company_id: str,
        namespace: str,
        wiki_page_id: str,
    ) -> list[Self]:
        """Комментарии страницы, ORDER BY created_at ASC. Предела нет. Пустые поля не проверяются."""
        return await (
            cls.objects.filter(
                company_id=company_id,
                namespace=namespace,
                wiki_page_id=wiki_page_id,
            )
            .order_by("created_at")
            .all()
        )

    @classmethod
    async def create(cls, comment: Self) -> Self:
        return await cls.objects.create(instance=comment)

    @classmethod
    async def in_namespace(
        cls,
        company_id: str,
        namespace: str,
        wiki_comment_id: str,
    ) -> Self | None:
        return await cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            wiki_comment_id=wiki_comment_id,
        ).get_or_none()

    @classmethod
    async def delete_in_namespace(
        cls,
        company_id: str,
        namespace: str,
        wiki_comment_id: str,
    ) -> int:
        return await cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            wiki_comment_id=wiki_comment_id,
        ).delete()
