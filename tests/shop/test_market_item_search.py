"""Поиск проекции витрины: страница, чужой магазин и пустой запрос."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.shop.models.market_item import ShopMarketItem


async def test_search_page_ranks_match_and_skips_other_shop(unique_id: str) -> None:
    """Имя с запросом выше чужого товара; магазин вне списка не возвращается."""
    shop_id = f"shop_{unique_id}"
    other_shop_id = f"shop_other_{unique_id}"
    now = datetime.now(UTC)
    cake = ShopMarketItem(
        shop_market_item_id=f"{shop_id}:cake",
        shop_id=shop_id,
        product_id=f"cake_{unique_id}",
        name=f"Medovik{unique_id}",
        description="sweet",
        portion="1",
        badges=["hit"],
        price_minor=120,
        photo_file_id=None,
        updated_at=now,
    )
    soup = ShopMarketItem(
        shop_market_item_id=f"{shop_id}:soup",
        shop_id=shop_id,
        product_id=f"soup_{unique_id}",
        name=f"Borscht{unique_id}",
        description="hot",
        portion="1",
        badges=[],
        price_minor=80,
        photo_file_id=None,
        updated_at=now,
    )
    foreign = ShopMarketItem(
        shop_market_item_id=f"{other_shop_id}:cake",
        shop_id=other_shop_id,
        product_id=f"foreign_{unique_id}",
        name=f"Medovik{unique_id}",
        description="foreign",
        portion="1",
        badges=[],
        price_minor=10,
        photo_file_id=None,
        updated_at=now,
    )
    try:
        await ShopMarketItem.replace_for_shop(shop_id, [cake, soup])
        await ShopMarketItem.replace_for_shop(other_shop_id, [foreign])
        hits, total = await ShopMarketItem.search_page_by_score_desc(
            [shop_id],
            needle=f"Medovik{unique_id}",
            like=f"%Medovik{unique_id}%",
            limit=10,
            offset=0,
        )
        assert total == 1
        assert [hit.product_id for hit in hits] == [f"cake_{unique_id}"]
        assert hits[0].badges == ["hit"]
        assert hits[0].price_minor == 120
        assert hits[0].score > 0
        with pytest.raises(ValueError, match="needle is required"):
            _ = await ShopMarketItem.search_page_by_score_desc(
                [shop_id], needle="", like="%%", limit=10, offset=0
            )
        with pytest.raises(ValueError, match="shop_ids is required"):
            _ = await ShopMarketItem.search_page_by_score_desc(
                [], needle="Medovik", like="%Medovik%", limit=10, offset=0
            )
    finally:
        await ShopMarketItem.delete_by_shop(shop_id)
        await ShopMarketItem.delete_by_shop(other_shop_id)
