"""Предложение NetWorkle: дубликат или пропущенная сущность."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index

from core.models.platform_model import PlatformModel, instant_field
from core.pagination import OffsetPage
from core.types import JsonObject


class NetworkleSuggest(PlatformModel):
    """Строка ``networkle_suggests``. Ключ — ``suggest_id``."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "networkle_suggests"
        indexes: list[Index] = [
            Index(["company_id", "namespace", "status"]),
        ]

    suggest_id: str = DbField(db_pk=True, max_length=100)
    company_id: str = DbField(max_length=100, db_index=True)
    namespace: str = DbField(max_length=100, db_index=True)
    suggest_type: str = DbField(max_length=32)
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    status: str = DbField(default="pending", max_length=32, db_index=True)
    target_entity_ids: list[str] = DbField(default_factory=list, db_type="JSONB")
    payload: JsonObject = DbField(default_factory=dict, db_type="JSONB")

    @classmethod
    async def create(cls, row: Self) -> Self:
        return await cls.objects.create(instance=row)

    @classmethod
    async def page_by_status_created_at_desc(
        cls,
        company_id: str,
        namespace: str,
        status: str | None,
        *,
        limit: int,
        offset: int,
    ) -> OffsetPage[NetworkleSuggest]:
        """Страница подсказок, ORDER BY created_at DESC. Пустой status не фильтрует."""
        if limit < 1:
            raise ValueError("limit must be positive")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        rows = cls.objects.filter(company_id=company_id, namespace=namespace)
        if status is not None and status != "":
            rows = rows.filter(status=status)
        total = await rows.count()
        fetched = await rows.order_by("-created_at").limit(limit).offset(offset).all()
        items = [NetworkleSuggest.model_validate(row) for row in fetched]
        return OffsetPage[NetworkleSuggest](items=items, total=total, limit=limit, offset=offset)

    @classmethod
    async def by_suggest_id(
        cls, company_id: str, namespace: str, suggest_id: str
    ) -> Self | None:
        return await cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            suggest_id=suggest_id,
        ).get_or_none()

    @classmethod
    async def latest_for_targets_by_created_at_desc(
        cls,
        *,
        company_id: str,
        namespace: str,
        suggest_type: str,
        target_entity_ids: list[str],
        statuses: list[str],
    ) -> Self | None:
        """Последняя подсказка с этими целями, ORDER BY created_at DESC."""
        if len(statuses) == 0:
            raise ValueError("statuses are required")
        return await (
            cls.objects.filter(
                company_id=company_id,
                namespace=namespace,
                suggest_type=suggest_type,
                target_entity_ids=target_entity_ids,
                status__in=statuses,
            )
            .order_by("-created_at")
            .first()
        )

    @classmethod
    async def list_for_target_batches_by_created_at_desc(
        cls,
        *,
        company_id: str,
        namespace: str,
        suggest_type: str,
        target_entity_ids_batches: list[list[str]],
        statuses: list[str],
    ) -> list[Self]:
        """Подсказки по наборам целей, ORDER BY created_at DESC."""
        if len(statuses) == 0:
            raise ValueError("statuses are required")
        if len(target_entity_ids_batches) == 0:
            raise ValueError("target batches are required")
        return await (
            cls.objects.filter(
                company_id=company_id,
                namespace=namespace,
                suggest_type=suggest_type,
                target_entity_ids__in=target_entity_ids_batches,
                status__in=statuses,
            )
            .order_by("-created_at")
            .all()
        )

    @classmethod
    async def mark_status(
        cls,
        suggest: Self,
        status: str,
        updated_at: datetime,
    ) -> int:
        return await cls.objects.filter(
            suggest_id=suggest.suggest_id,
            company_id=suggest.company_id,
            namespace=suggest.namespace,
        ).update(using="networkle", status=status, updated_at=updated_at)
