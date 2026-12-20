"""Таблица shop_market_items — поисковая проекция листингов витрин.

Строки держат эффективный (resolved) контент: имя/описание/фото
после цепочки ``shop:<shop_id> → shop → base`` общего каталога.
Заполняется пересборкой в ``AggregateService.sync_shop_items`` —
из ребилда снапшота и consumer-группы ``shop`` на события
``catalog/product/*``. Прямой trgm-поиск по ``shop_products``
невозможен: контента там больше нет.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from core.models import StrictBaseModel
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, JsonValue, SqlParameterValue, require_json_object


class ShopMarketSearchHit(StrictBaseModel):
    """Строка поиска по проекции витрин, ORDER BY score DESC, name ASC."""

    shop_id: str
    product_id: str
    name: str
    description: str
    portion: str
    badges: list[str]
    price_minor: int
    photo_file_id: str | None
    score: float


def _search_text(row: JsonObject, key: str) -> str:
    value = row[key]
    if not isinstance(value, str):
        raise RuntimeError(f"market search {key} must be a string")
    return value


def _search_hit(row: JsonValue) -> ShopMarketSearchHit:
    parsed = require_json_object(row, "shop market search")
    badges_raw = parsed["badges"]
    if not isinstance(badges_raw, list):
        raise RuntimeError("market search badges must be a list of strings")
    badges: list[str] = []
    for item in badges_raw:
        if not isinstance(item, str):
            raise RuntimeError("market search badges must be a list of strings")
        badges.append(item)
    price = parsed["price_minor"]
    if isinstance(price, bool) or not isinstance(price, int):
        raise RuntimeError("market search price_minor must be an int")
    score = parsed["score"]
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise RuntimeError("market search score must be a number")
    photo = parsed["photo_file_id"]
    if photo is not None and not isinstance(photo, str):
        raise RuntimeError("market search photo_file_id must be a string or null")
    return ShopMarketSearchHit(
        shop_id=_search_text(parsed, "shop_id"),
        product_id=_search_text(parsed, "product_id"),
        name=_search_text(parsed, "name"),
        description=_search_text(parsed, "description"),
        portion=_search_text(parsed, "portion"),
        badges=badges,
        price_minor=price,
        photo_file_id=photo,
        score=float(score),
    )


class ShopMarketItem(PlatformModel):
    """Поисковая строка витрины. Таблица ``shop_market_items``."""

    __database_alias__: ClassVar[str | None] = "shop"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "shop_market_items"
        indexes: list[Index] = [
            Index(["shop_id", "product_id"], unique=True),
            Index(["product_id"]),
        ]

    shop_market_item_id: str = DbField(db_pk=True, max_length=128)
    """Детерминированный PK ``{shop_id}:{product_id}`` — upsert без lookup."""
    shop_id: str = DbField(max_length=64)
    product_id: str = DbField(max_length=64)
    name: str = DbField(max_length=300)
    description: str = DbField(default="", max_length=1000)
    portion: str = DbField(default="", max_length=50)
    badges: list[str] = DbField(default_factory=list, db_type="JSONB")
    price_minor: int = DbField(ge=0)
    photo_file_id: str | None = DbField(default=None, max_length=64)
    updated_at: datetime = instant_field()

    @classmethod
    async def replace_for_shop(
        cls, shop_id: str, items: list[Self]
    ) -> None:
        """Полная замена проекции витрины — атомарно в своей базе.

        Лок по ``shop_id`` сериализует пересборки (запрос и воркер
        пересобирают одну витрину конкурентно): без него delete+insert
        двух транзакций бьётся о PK ``{shop_id}:{product_id}``.
        """
        async with atomic(using="shop"):
            _ = await execute_raw(
                "SELECT pg_advisory_xact_lock(hashtext($1)::bigint) AS locked",
                [f"shop_market_items:{shop_id}"],
                using="shop",
            )
            await cls.delete_by_shop(shop_id)
            if items:
                _ = await cls.objects.bulk_create(items)

    @classmethod
    async def search_page_by_score_desc(
        cls,
        shop_ids: list[str],
        *,
        needle: str,
        like: str,
        limit: int,
        offset: int,
    ) -> tuple[list[ShopMarketSearchHit], int]:
        """Страница проекции, ORDER BY score DESC, name ASC."""
        if not shop_ids:
            raise ValueError("shop_ids is required")
        if needle == "":
            raise ValueError("needle is required")
        if limit < 1 or offset < 0:
            raise ValueError("limit must be positive and offset must be >= 0")
        in_clause = ", ".join(f"${index + 3}" for index in range(len(shop_ids)))
        tail = len(shop_ids) + 3
        where = (
            " FROM shop_market_items WHERE shop_id IN ("
            + in_clause
            + """)
              AND (
                  name ILIKE $2 ESCAPE '\\'
                  OR COALESCE(description, '') ILIKE $2 ESCAPE '\\'
                  OR name % $1::text
                  OR name <% $1::text
                  OR COALESCE(description, '') % $1::text
                  OR COALESCE(description, '') <% $1::text
              )"""
        )
        params: list[SqlParameterValue] = [needle, like, *shop_ids]
        rows = await execute_raw(
            (
                "SELECT shop_id, product_id, name, description, portion, badges, "
                + "price_minor, photo_file_id, GREATEST("
                + "word_similarity($1::text, name), "
                + "word_similarity($1::text, COALESCE(description, '')) * 0.5"
                + ") AS score"
                + where
                + f" ORDER BY score DESC, name ASC LIMIT ${tail} OFFSET ${tail + 1}"
            ),
            [*params, limit, offset],
            using="shop",
        )
        count_rows = await execute_raw(
            "SELECT count(*) AS total" + where,
            params,
            using="shop",
        )
        if len(count_rows) != 1:
            raise RuntimeError("market search count returned no row")
        total_row = require_json_object(count_rows[0], "shop market search count")
        total = total_row["total"]
        if isinstance(total, bool) or not isinstance(total, int):
            raise RuntimeError("market search total must be an int")
        return [_search_hit(row) for row in rows], total

    @classmethod
    async def delete_by_shop(cls, shop_id: str) -> None:
        _ = await cls.objects.filter(shop_id=shop_id).delete()
