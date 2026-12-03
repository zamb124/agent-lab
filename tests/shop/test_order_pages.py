"""Окна заказов витрины и покупателя: порядок, статус и чужие строки."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from apps.shop.models.enums import ShopDeliveryType, ShopOrderStatus
from apps.shop.models.order import ShopOrder
from apps.shop.models.order_item import ShopOrderItem
from apps.shop.models.shop import Shop
from apps.shop.services.order_service import ShopOrderService


def _shop(*, shop_id: str, company_id: str, slug: str, now: datetime) -> Shop:
    return Shop(
        shop_id=shop_id,
        company_id=company_id,
        slug=slug,
        name=slug,
        created_by_user_id=f"user-{company_id}",
        created_at=now,
        updated_at=now,
    )


def _order(
    *,
    shop_id: str,
    order_id: str,
    customer_id: str,
    status: ShopOrderStatus,
    created_at: datetime,
) -> ShopOrder:
    return ShopOrder(
        shop_order_id=order_id,
        shop_id=shop_id,
        public_code=order_id[:16],
        status=status,
        customer_name="Guest",
        customer_phone="+70000000000",
        customer_id=customer_id,
        delivery_type=ShopDeliveryType.PICKUP,
        items_total_minor=100,
        total_minor=100,
        created_at=created_at,
        updated_at=created_at,
        status_changed_at=created_at,
    )


async def test_order_pages_keep_shop_customer_and_status(unique_id: str) -> None:
    """Более поздний заказ первый. Чужая витрина, чужой покупатель и другой статус в total не входят."""
    company_id = f"ord-page-{unique_id}"
    customer_id = f"cust-{unique_id}"
    other_customer_id = f"cust-other-{unique_id}"
    shop_id = f"shop-a-{unique_id}"
    other_shop_id = f"shop-b-{unique_id}"
    base = datetime(2026, 10, 1, tzinfo=timezone.utc)
    newer_id = f"ord-new-{unique_id}"
    older_id = f"ord-old-{unique_id}"
    done_id = f"ord-done-{unique_id}"
    foreign_shop_id = f"ord-foreign-shop-{unique_id}"
    foreign_customer_id = f"ord-foreign-cust-{unique_id}"
    shop = _shop(shop_id=shop_id, company_id=company_id, slug=f"a{unique_id}"[:40], now=base)
    other_shop = _shop(
        shop_id=other_shop_id,
        company_id=company_id,
        slug=f"b{unique_id}"[:40],
        now=base,
    )
    newer = _order(
        shop_id=shop_id,
        order_id=newer_id,
        customer_id=customer_id,
        status=ShopOrderStatus.NEW,
        created_at=base + timedelta(seconds=2),
    )
    older = _order(
        shop_id=shop_id,
        order_id=older_id,
        customer_id=customer_id,
        status=ShopOrderStatus.ACCEPTED,
        created_at=base,
    )
    done = _order(
        shop_id=shop_id,
        order_id=done_id,
        customer_id=customer_id,
        status=ShopOrderStatus.DONE,
        created_at=base + timedelta(seconds=1),
    )
    foreign_shop_order = _order(
        shop_id=other_shop_id,
        order_id=foreign_shop_id,
        customer_id=customer_id,
        status=ShopOrderStatus.NEW,
        created_at=base + timedelta(seconds=3),
    )
    foreign_customer_order = _order(
        shop_id=shop_id,
        order_id=foreign_customer_id,
        customer_id=other_customer_id,
        status=ShopOrderStatus.NEW,
        created_at=base + timedelta(seconds=4),
    )
    newer_item = ShopOrderItem(
        shop_order_item_id=f"item-new-{unique_id}",
        order_id=newer_id,
        product_id=f"prod-{unique_id}",
        name_snapshot="Soup",
        price_minor=100,
        qty=2,
    )
    older_item = ShopOrderItem(
        shop_order_item_id=f"item-old-{unique_id}",
        order_id=older_id,
        product_id=f"prod-{unique_id}",
        name_snapshot="Bread",
        price_minor=50,
        qty=1,
    )
    service = ShopOrderService.__new__(ShopOrderService)
    try:
        _ = await Shop.objects.create(instance=shop)
        _ = await Shop.objects.create(instance=other_shop)
        for row in (newer, older, done, foreign_shop_order, foreign_customer_order):
            _ = await ShopOrder.objects.create(instance=row)
        _ = await ShopOrderItem.objects.create(instance=newer_item)
        _ = await ShopOrderItem.objects.create(instance=older_item)

        shop_page = await service.list_orders(shop, limit=1, offset=0)
        assert shop_page.total == 4
        assert shop_page.limit == 1
        assert [row.shop_order_id for row in shop_page.items] == [foreign_customer_id]
        status_new_page = await service.list_orders(shop, status=ShopOrderStatus.NEW, limit=10, offset=0)
        assert status_new_page.total == 2
        assert [row.shop_order_id for row in status_new_page.items] == [
            foreign_customer_id,
            newer_id,
        ]
        empty_shop = await service.list_orders(shop, limit=1, offset=shop_page.total)
        assert empty_shop.items == []
        assert empty_shop.total == shop_page.total

        history = await service.list_customer_orders(customer_id, limit=1, offset=0)
        assert history.page.total == 4
        assert [row.shop_order_id for row in history.page.items] == [foreign_shop_id]
        assert set(history.shops) == {other_shop_id}
        assert history.items_by_order == {}
        active = await service.list_customer_orders(
            customer_id,
            statuses=[ShopOrderStatus.NEW, ShopOrderStatus.ACCEPTED],
            limit=10,
            offset=0,
        )
        assert active.page.total == 3
        assert [row.shop_order_id for row in active.page.items] == [
            foreign_shop_id,
            newer_id,
            older_id,
        ]
        assert set(active.shops) == {shop_id, other_shop_id}
        assert [item.name_snapshot for item in active.items_by_order[newer_id]] == ["Soup"]
        assert [item.name_snapshot for item in active.items_by_order[older_id]] == ["Bread"]
        assert foreign_shop_id not in active.items_by_order
        unfiltered = await service.list_customer_orders(customer_id, statuses=[], limit=10)
        assert unfiltered.page.total == history.page.total
        with pytest.raises(ValueError, match="limit must be >= 1"):
            _ = await service.list_orders(shop, limit=0)
        with pytest.raises(ValueError, match="offset must be >= 0"):
            _ = await service.list_customer_orders(customer_id, offset=-1)
    finally:
        _ = await ShopOrderItem.objects.filter(order_id=newer_id).delete()
        _ = await ShopOrderItem.objects.filter(order_id=older_id).delete()
        _ = await ShopOrder.objects.filter(shop_id=shop_id).delete()
        _ = await ShopOrder.objects.filter(shop_id=other_shop_id).delete()
        _ = await Shop.objects.filter(shop_id=shop_id).delete()
        _ = await Shop.objects.filter(shop_id=other_shop_id).delete()
