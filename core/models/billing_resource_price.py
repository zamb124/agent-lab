"""Переопределение базовой цены ресурса. ``company_id`` пустой — каталог платформы."""

from __future__ import annotations

from typing import ClassVar

from oxyde import Field as DbField
from oxyde import Index, atomic

from core.models.platform_model import PlatformModel

PLATFORM_PRICE_COMPANY_ID = ""


class BillingResourcePrice(PlatformModel):
    """Цена ``category``/``resource_name``. Пустой ``company_id`` — платформа, иначе компания."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    price_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "billing_resource_prices"
        indexes: list[Index] = [
            Index(["company_id", "category", "resource_name"], unique=True),
        ]

    company_id: str = DbField(default=PLATFORM_PRICE_COMPANY_ID, db_index=True)
    category: str = DbField()
    resource_name: str = DbField()
    amount: float = DbField()

    @classmethod
    async def catalog_for_company(cls, company_id: str) -> dict[str, dict[str, float]]:
        rows = await cls.objects.filter(company_id=company_id).all()
        catalog: dict[str, dict[str, float]] = {}
        for row in rows:
            catalog.setdefault(row.category, {})[row.resource_name] = row.amount
        return catalog

    @classmethod
    async def replace_catalog(
        cls,
        company_id: str,
        catalog: dict[str, dict[str, float]],
    ) -> None:
        async with atomic(using="shared"):
            _ = await cls.objects.filter(company_id=company_id).delete()
            for category, resources in catalog.items():
                for resource_name, amount in resources.items():
                    _ = await cls.objects.create(
                        instance=cls(
                            price_id=f"{company_id}:{category}:{resource_name}",
                            company_id=company_id,
                            category=category,
                            resource_name=resource_name,
                            amount=float(amount),
                        )
                    )
