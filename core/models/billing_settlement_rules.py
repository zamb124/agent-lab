"""Документ правил settlement. ``rules_id`` компании или ``platform``."""

from __future__ import annotations

from typing import ClassVar, Self

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel
from core.types import JsonObject

PLATFORM_SETTLEMENT_RULES_ID = "platform"


class BillingSettlementRules(PlatformModel):
    """Один JSON-документ правил на компанию. ``platform`` — старый глобальный каталог."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    rules_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "billing_settlement_rules"

    company_id: str = DbField(db_index=True)
    document: JsonObject = DbField(default_factory=dict)

    @classmethod
    async def for_scope(cls, rules_id: str) -> Self | None:
        if rules_id.strip() == "":
            raise ValueError("rules_id is required")
        return await cls.get(rules_id)

    @classmethod
    async def save_document(cls, rules_id: str, company_id: str, document: JsonObject) -> None:
        if rules_id.strip() == "":
            raise ValueError("rules_id is required")
        _ = await cls.set(
            cls(rules_id=rules_id, company_id=company_id, document=document)
        )
