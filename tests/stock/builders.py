from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from apps.stock.di import StockDi
from apps.stock.models import (
    StockLayoutPreset,
    StockMove,
    StockOperationCode,
    StockOperationType,
    StockQuant,
    StockRemovalStrategy,
    StockTracking,
    StockValueLayer,
    StockWarehouse,
    ValuationMethod,
)
from apps.stock.models.api import StockMoveSpec, StockProductView
from apps.stock.models.enums import StockLocationUsage
from apps.stock.models.location import StockLocation
from apps.stock.models.move_line import StockMoveLine
from core.catalog.models import CatalogUom


@dataclass
class StockEnv:
    """Склад + продукт + типы операций свежей компании."""

    di: StockDi
    company_id: str
    warehouse: StockWarehouse
    op_types: dict[StockOperationCode, StockOperationType]
    product: StockProductView
    uom_id: str


async def make_stock_env(
    di: StockDi, company_id: str, unique: str, valuation: ValuationMethod
) -> StockEnv:
    await di.company_init_service.init_company_stock(company_id=company_id)
    warehouse = await di.warehouse_service.create_warehouse(
        company_id=company_id,
        code=f"WH{unique[:8]}",
        name=f"Warehouse {unique}",
        owner_user_id="test_user",
        layout_preset=StockLayoutPreset.SIMPLE,
        removal_strategy=StockRemovalStrategy.FIFO,
    )
    uom = await CatalogUom.objects.filter(company_id=company_id, name="Units").first()
    assert uom is not None
    product = await di.stock_catalog_service.create_product(
        company_id=company_id,
        name=f"Widget {unique}",
        sku=f"SKU-{unique}",
        uom_id=uom.uom_id,
        valuation_method=valuation,
        standard_price=Decimal("0"),
        tracking=StockTracking.NONE,
        is_storable=True,
        category="general",
    )
    op_types = {
        op.code: op
        for op in await di.warehouse_service.list_operation_types(
            company_id=company_id, warehouse_id=warehouse.warehouse_id
        )
    }
    return StockEnv(
        di=di,
        company_id=company_id,
        warehouse=warehouse,
        op_types=op_types,
        product=product,
        uom_id=uom.uom_id,
    )


async def receipt(
    env: StockEnv,
    qty: Decimal,
    unit_price: Decimal | None,
) -> str:
    """INCOMING supplier→stock через полный цикл; возвращает transfer_id."""
    op = env.op_types[StockOperationCode.INCOMING]
    transfer = await env.di.move_engine.create_transfer(
        company_id=env.company_id,
        warehouse_id=env.warehouse.warehouse_id,
        operation_type_id=op.operation_type_id,
        partner_entity_id=None,
        owner_entity_id=None,
        scheduled_at=None,
        origin_document_type=None,
        origin_document_id=None,
        barcode=None,
        moves=[
            StockMoveSpec(
                product_id=env.product.product_id,
                product_qty=qty,
                uom_id=env.uom_id,
                unit_price=unit_price,
            )
        ],
    )
    _ = await env.di.move_engine.confirm_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    _ = await env.di.move_engine.assign_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    _ = await env.di.move_engine.validate_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    return transfer.transfer_id


async def delivery(env: StockEnv, qty: Decimal) -> str:
    op = env.op_types[StockOperationCode.OUTGOING]
    transfer = await env.di.move_engine.create_transfer(
        company_id=env.company_id,
        warehouse_id=env.warehouse.warehouse_id,
        operation_type_id=op.operation_type_id,
        partner_entity_id=None,
        owner_entity_id=None,
        scheduled_at=None,
        origin_document_type=None,
        origin_document_id=None,
        barcode=None,
        moves=[
            StockMoveSpec(
                product_id=env.product.product_id,
                product_qty=qty,
                uom_id=env.uom_id,
            )
        ],
    )
    _ = await env.di.move_engine.confirm_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    _ = await env.di.move_engine.assign_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    _ = await env.di.move_engine.validate_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    return transfer.transfer_id


async def value_layers(env: StockEnv) -> list[StockValueLayer]:
    return (
        await StockValueLayer.objects.filter(
            company_id=env.company_id, product_id=env.product.product_id
        )
        .order_by("entry_no")
        .all()
    )


async def create_bin(env: StockEnv, suffix: str) -> StockLocation:
    return await env.di.topology_service.create_location(
        company_id=env.company_id,
        warehouse_id=env.warehouse.warehouse_id,
        parent_id=env.warehouse.view_location_id,
        name=f"BIN-{suffix}",
        usage=StockLocationUsage.BIN,
        barcode=None,
    )


async def reserved_move(env: StockEnv, qty: Decimal) -> StockMove:
    op = env.op_types[StockOperationCode.OUTGOING]
    transfer = await env.di.move_engine.create_transfer(
        company_id=env.company_id,
        warehouse_id=env.warehouse.warehouse_id,
        operation_type_id=op.operation_type_id,
        partner_entity_id=None,
        owner_entity_id=None,
        scheduled_at=None,
        origin_document_type=None,
        origin_document_id=None,
        barcode=None,
        moves=[
            StockMoveSpec(
                product_id=env.product.product_id,
                product_qty=qty,
                uom_id=env.uom_id,
                unit_price=None,
            )
        ],
    )
    _ = await env.di.move_engine.confirm_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    _ = await env.di.move_engine.assign_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    moves = await StockMove.list_for_transfer_by_created_at_asc(
        env.company_id, transfer.transfer_id
    )
    return moves[0]


async def stock_quant(env: StockEnv) -> StockQuant | None:
    return await StockQuant.by_key(
        company_id=env.company_id,
        product_id=env.product.product_id,
        location_id=env.warehouse.stock_location_id,
        lot_id=None,
        owner_entity_id=None,
    )


async def tracked_env(stock_di, unique_id: str, tracking: StockTracking):
    """Склад + продукт с трассировкой (партия/серийник)."""
    env = await make_stock_env(stock_di, f"co-{unique_id}", unique_id, ValuationMethod.FIFO)
    env.product = await stock_di.stock_catalog_service.create_product(
        company_id=env.company_id,
        name=f"Tracked {unique_id}",
        sku=f"TRK-{unique_id}",
        uom_id=env.uom_id,
        valuation_method=ValuationMethod.FIFO,
        standard_price=Decimal("0"),
        tracking=tracking,
        is_storable=True,
        category="general",
    )
    return env


async def tracked_product(env: StockEnv, suffix: str, tracking: StockTracking, **kwargs):
    return await env.di.stock_catalog_service.create_product(
        company_id=env.company_id,
        name=f"Trk {suffix}",
        sku=f"TRK-{suffix}",
        uom_id=env.uom_id,
        valuation_method=ValuationMethod.FIFO,
        standard_price=Decimal("0"),
        tracking=tracking,
        is_storable=True,
        category="general",
        **kwargs,
    )


async def create_lot(env: StockEnv, product_id: str, name: str, **kwargs):
    return await env.di.stock_catalog_service.create_lot(
        company_id=env.company_id,
        product_id=product_id,
        name=name,
        barcode=kwargs.get("barcode"),
        expiration_at=kwargs.get("expiration_at"),
    )


async def receive_lot(env: StockEnv, product_id: str, qty: Decimal, lot_id: str) -> str:
    """Приход трассируемого товара: строке присваиваем партию."""
    op = env.op_types[StockOperationCode.INCOMING]
    transfer = await env.di.move_engine.create_transfer(
        company_id=env.company_id,
        warehouse_id=env.warehouse.warehouse_id,
        operation_type_id=op.operation_type_id,
        partner_entity_id=None,
        owner_entity_id=None,
        scheduled_at=None,
        origin_document_type=None,
        origin_document_id=None,
        barcode=None,
        moves=[
            StockMoveSpec(
                product_id=product_id,
                product_qty=qty,
                uom_id=env.uom_id,
            )
        ],
    )
    for step in ("confirm", "assign"):
        _ = await getattr(env.di.move_engine, f"{step}_transfer")(
            company_id=env.company_id,
            transfer_id=transfer.transfer_id,
        )
    lines = await StockMoveLine.list_for_moves_by_created_at_asc(
        env.company_id,
        [
            m.move_id
            for m in await StockMove.list_for_transfer_by_created_at_asc(
                env.company_id, transfer.transfer_id
            )
        ],
    )
    _ = await env.di.task_service.update_move_line(
        company_id=env.company_id,
        move_line_id=lines[0].move_line_id,
        done_quantity=None,
        picked=None,
        lot_id=lot_id,
        location_dest_id=None,
    )
    _ = await env.di.move_engine.validate_transfer(
        company_id=env.company_id, transfer_id=transfer.transfer_id
    )
    return transfer.transfer_id


async def stock_env(
    stock_di: StockDi, unique_id: str, valuation: ValuationMethod = ValuationMethod.FIFO
) -> StockEnv:
    return await make_stock_env(stock_di, f"co-{unique_id}", unique_id, valuation)
