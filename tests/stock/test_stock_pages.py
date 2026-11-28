"""Страницы склада: порядок, фильтр и чужая компания."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from apps.stock.models.enums import (
    StockRemovalStrategy,
    StockTransferState,
    ValuationMethod,
)
from apps.stock.models.product import StockProduct
from apps.stock.models.quant import StockQuant
from apps.stock.models.transfer import StockTransfer
from apps.stock.models.warehouse import StockWarehouse
from apps.stock.services.placement_service import PlacementService
from apps.stock.services.warehouse_service import WarehouseService


def _warehouse(
    *,
    warehouse_id: str,
    company_id: str,
    code: str,
    now: datetime,
) -> StockWarehouse:
    return StockWarehouse(
        warehouse_id=warehouse_id,
        company_id=company_id,
        code=code,
        name=code,
        view_location_id=f"view-{warehouse_id}",
        stock_location_id=f"stock-{warehouse_id}",
        removal_strategy=StockRemovalStrategy.FIFO,
        created_at=now,
    )


def _product(
    *,
    product_id: str,
    company_id: str,
    created_at: datetime,
) -> StockProduct:
    return StockProduct(
        product_id=product_id,
        company_id=company_id,
        valuation_method=ValuationMethod.STANDARD,
        created_at=created_at,
        updated_at=created_at,
    )


def _transfer(
    *,
    transfer_id: str,
    company_id: str,
    warehouse_id: str,
    state: StockTransferState,
    created_at: datetime,
) -> StockTransfer:
    return StockTransfer(
        transfer_id=transfer_id,
        company_id=company_id,
        warehouse_id=warehouse_id,
        operation_type_id=f"op-{transfer_id}",
        name=transfer_id,
        state=state,
        created_at=created_at,
        updated_at=created_at,
    )


def _quant(
    *,
    quant_id: str,
    company_id: str,
    warehouse_id: str,
    product_id: str,
    location_id: str,
    now: datetime,
) -> StockQuant:
    return StockQuant(
        quant_id=quant_id,
        company_id=company_id,
        warehouse_id=warehouse_id,
        product_id=product_id,
        location_id=location_id,
        quantity=Decimal("1"),
        in_date=now,
        created_at=now,
        updated_at=now,
    )


async def test_stock_pages_keep_company_order_and_filters(unique_id: str) -> None:
    """Склад по коду, фасет по времени, накладная по времени, остаток по товару и ячейке."""
    company_id = f"stk-page-{unique_id}"
    other_company_id = f"stk-other-{unique_id}"
    base = datetime(2026, 11, 1, tzinfo=timezone.utc)
    warehouse_a = f"wh-a-{unique_id}"
    warehouse_b = f"wh-b-{unique_id}"
    foreign_warehouse = f"wh-f-{unique_id}"
    product_early = f"prod-a-{unique_id}"
    product_late = f"prod-b-{unique_id}"
    foreign_product = f"prod-f-{unique_id}"
    transfer_old = f"tr-old-{unique_id}"
    transfer_new = f"tr-new-{unique_id}"
    transfer_other_wh = f"tr-b-{unique_id}"
    foreign_transfer = f"tr-f-{unique_id}"
    location_a = f"loc-a-{unique_id}"
    location_b = f"loc-b-{unique_id}"
    warehouses = WarehouseService.__new__(WarehouseService)
    placement = PlacementService.__new__(PlacementService)
    try:
        _ = await StockWarehouse.create(
            _warehouse(
                warehouse_id=warehouse_b,
                company_id=company_id,
                code=f"b-{unique_id}",
                now=base,
            )
        )
        _ = await StockWarehouse.create(
            _warehouse(
                warehouse_id=warehouse_a,
                company_id=company_id,
                code=f"a-{unique_id}",
                now=base,
            )
        )
        _ = await StockWarehouse.create(
            _warehouse(
                warehouse_id=foreign_warehouse,
                company_id=other_company_id,
                code=f"a-{unique_id}",
                now=base,
            )
        )
        _ = await StockProduct.create(
            _product(
                product_id=product_early,
                company_id=company_id,
                created_at=base,
            )
        )
        _ = await StockProduct.create(
            _product(
                product_id=product_late,
                company_id=company_id,
                created_at=base + timedelta(seconds=2),
            )
        )
        _ = await StockProduct.create(
            _product(
                product_id=foreign_product,
                company_id=other_company_id,
                created_at=base + timedelta(seconds=5),
            )
        )
        for row in (
            _transfer(
                transfer_id=transfer_old,
                company_id=company_id,
                warehouse_id=warehouse_a,
                state=StockTransferState.DRAFT,
                created_at=base,
            ),
            _transfer(
                transfer_id=transfer_new,
                company_id=company_id,
                warehouse_id=warehouse_a,
                state=StockTransferState.DONE,
                created_at=base + timedelta(seconds=2),
            ),
            _transfer(
                transfer_id=transfer_other_wh,
                company_id=company_id,
                warehouse_id=warehouse_b,
                state=StockTransferState.DRAFT,
                created_at=base + timedelta(seconds=1),
            ),
            _transfer(
                transfer_id=foreign_transfer,
                company_id=other_company_id,
                warehouse_id=foreign_warehouse,
                state=StockTransferState.DONE,
                created_at=base + timedelta(seconds=5),
            ),
        ):
            _ = await StockTransfer.create(row)
        for row in (
            _quant(
                quant_id=f"q-ab-{unique_id}",
                company_id=company_id,
                warehouse_id=warehouse_a,
                product_id=product_early,
                location_id=location_b,
                now=base,
            ),
            _quant(
                quant_id=f"q-aa-{unique_id}",
                company_id=company_id,
                warehouse_id=warehouse_a,
                product_id=product_early,
                location_id=location_a,
                now=base,
            ),
            _quant(
                quant_id=f"q-ba-{unique_id}",
                company_id=company_id,
                warehouse_id=warehouse_a,
                product_id=product_late,
                location_id=location_a,
                now=base,
            ),
            _quant(
                quant_id=f"q-f-{unique_id}",
                company_id=other_company_id,
                warehouse_id=foreign_warehouse,
                product_id=foreign_product,
                location_id=location_a,
                now=base,
            ),
        ):
            _ = await StockQuant.objects.create(instance=row)

        warehouses_page = await warehouses.list_warehouses(
            company_id=company_id, limit=1, offset=0
        )
        assert warehouses_page.total == 2
        assert [row.warehouse_id for row in warehouses_page.items] == [warehouse_a]
        warehouses_next = await warehouses.list_warehouses(
            company_id=company_id, limit=1, offset=1
        )
        assert [row.warehouse_id for row in warehouses_next.items] == [warehouse_b]
        warehouses_empty = await warehouses.list_warehouses(
            company_id=company_id, limit=1, offset=2
        )
        assert warehouses_empty.items == []
        assert warehouses_empty.total == 2

        products = await StockProduct.page_by_created_at_desc(
            company_id, limit=1, offset=0
        )
        assert products.total == 2
        assert [row.product_id for row in products.items] == [product_late]
        products_next = await StockProduct.page_by_created_at_desc(
            company_id, limit=1, offset=1
        )
        assert [row.product_id for row in products_next.items] == [product_early]

        transfers = await warehouses.list_transfers(
            company_id=company_id,
            warehouse_id=None,
            state=None,
            limit=1,
            offset=0,
        )
        assert transfers.total == 3
        assert [row.transfer_id for row in transfers.items] == [transfer_new]
        drafts = await warehouses.list_transfers(
            company_id=company_id,
            warehouse_id=warehouse_a,
            state=StockTransferState.DRAFT,
            limit=10,
            offset=0,
        )
        assert drafts.total == 1
        assert [row.transfer_id for row in drafts.items] == [transfer_old]

        quants = await placement.list_quants(
            company_id=company_id,
            location_id=None,
            product_id=product_early,
            warehouse_id=warehouse_a,
            limit=10,
            offset=0,
        )
        assert quants.total == 2
        assert [(row.product_id, row.location_id) for row in quants.items] == [
            (product_early, location_a),
            (product_early, location_b),
        ]
        empty_locations = await placement.list_quants(
            company_id=company_id,
            location_id=None,
            product_id=None,
            warehouse_id=None,
            limit=10,
            offset=0,
            subtree_location_id=None,
        )
        assert empty_locations.total == 3
        no_locations = await StockQuant.page_by_product_id_and_location_id_asc(
            company_id,
            location_id=None,
            product_id=None,
            location_ids=[],
            limit=10,
            offset=0,
        )
        assert no_locations.items == []
        assert no_locations.total == 0
        with pytest.raises(ValueError, match="limit must be >= 1"):
            _ = await warehouses.list_warehouses(company_id=company_id, limit=0, offset=0)
        with pytest.raises(ValueError, match="offset must be >= 0"):
            _ = await StockTransfer.page_by_created_at_desc(
                company_id,
                warehouse_id=None,
                state=None,
                limit=1,
                offset=-1,
            )
    finally:
        _ = await StockQuant.objects.filter(company_id=company_id).delete()
        _ = await StockQuant.objects.filter(company_id=other_company_id).delete()
        _ = await StockTransfer.objects.filter(company_id=company_id).delete()
        _ = await StockTransfer.objects.filter(company_id=other_company_id).delete()
        _ = await StockProduct.objects.filter(company_id=company_id).delete()
        _ = await StockProduct.objects.filter(company_id=other_company_id).delete()
        _ = await StockWarehouse.objects.filter(company_id=company_id).delete()
        _ = await StockWarehouse.objects.filter(company_id=other_company_id).delete()
