"""Args-модели клиента и tools сервиса stock (WMS).

Поля зеркалят контракты `apps/stock/models/api.py` — сервис валидирует их же.
Для LLM-facing args даты/суммы — строки (ISO/Decimal-string), сервис парсит.
"""

from __future__ import annotations

from pydantic import Field

from core.models import StrictBaseModel
from core.utils.time import InstantText


class StockPageArgs(StrictBaseModel):
    limit: int = Field(default=100, ge=1, le=500, description="Максимум записей в ответе")
    offset: int = Field(default=0, ge=0, description="Число записей, которые нужно пропустить")


class StockWarehouseIdArgs(StrictBaseModel):
    warehouse_id: str = Field(min_length=1, description="Идентификатор склада")


class StockTransferIdArgs(StrictBaseModel):
    transfer_id: str = Field(min_length=1, description="Идентификатор складского документа")


class StockBarcodeResolveArgs(StrictBaseModel):
    barcode: str = Field(min_length=1, max_length=128, description="Штрихкод")


class StockQuantsListArgs(StockPageArgs):
    location_id: str | None = Field(default=None, description="Идентификатор места хранения")
    product_id: str | None = Field(default=None, description="Идентификатор товара")


class StockProductCreateArgs(StrictBaseModel):
    name: str = Field(min_length=1, max_length=255, description="Название товара")
    sku: str = Field(min_length=1, max_length=128, description="Артикул товара")
    uom_id: str = Field(min_length=1, description="Идентификатор единицы измерения")
    valuation_method: str = Field(
        description="standard | average | fifo | unvalued — обязателен с первого дня"
    )
    standard_price: str = Field(default="0", description="Стандартная стоимость единицы товара в виде десятичной строки")
    tracking: str = Field(default="none", description="none | lot | serial")
    is_storable: bool = Field(default=True, description="Вести количественный учёт остатков товара")
    category: str = Field(default="", max_length=128, description="Категория товара")
    barcodes: list[str] = Field(default_factory=list, max_length=20, description="Штрихкоды товара")
    weight: str | None = Field(default=None, description="Вес единицы товара в виде десятичной строки")
    volume: str | None = Field(default=None, description="Объём единицы товара в виде десятичной строки")
    removal_strategy: str | None = Field(
        default=None, description="fifo | lifo | fefo — переопределение для товара"
    )


class StockLocationsListArgs(StrictBaseModel):
    warehouse_id: str | None = Field(default=None, description="Идентификатор склада")


class StockMoveSpecArgs(StrictBaseModel):
    product_id: str = Field(min_length=1, description="Идентификатор товара")
    product_qty: str = Field(description="Количество в ЕИ документа (Decimal-string > 0)")
    uom_id: str = Field(min_length=1, description="Идентификатор единицы измерения")
    unit_price: str | None = Field(
        default=None, description="Входная цена документа (Decimal-string)"
    )
    location_id: str | None = Field(default=None, description="Идентификатор места хранения")
    location_dest_id: str | None = Field(default=None, description="Идентификатор места назначения")


class StockTransfersListArgs(StockPageArgs):
    warehouse_id: str | None = Field(default=None, description="Идентификатор склада")
    transfer_state: str | None = Field(
        default=None,
        description="draft | confirmed | partially_available | assigned | done | cancel",
    )


class StockTransferCreateArgs(StrictBaseModel):
    warehouse_id: str = Field(min_length=1, description="Идентификатор склада")
    operation_type_id: str = Field(min_length=1, description="Идентификатор типа складской операции")
    moves: list[StockMoveSpecArgs] = Field(min_length=1, description="Товары, количества и направления перемещений")
    partner_entity_id: str | None = Field(default=None, description="Идентификатор контрагента")
    owner_entity_id: str | None = Field(default=None, description="Идентификатор владельца товара")
    scheduled_at: InstantText | None = Field(default=None, description="ISO datetime")
    origin_document_type: str | None = Field(default=None, max_length=64, description="Тип документа-основания")
    origin_document_id: str | None = Field(default=None, max_length=64, description="Идентификатор документа-основания")
    barcode: str | None = Field(default=None, max_length=128, description="Штрихкод")


class StockMoveApplyDecisionArgs(StrictBaseModel):
    move_id: str = Field(min_length=1, description="Идентификатор движения товара")
    location_id: str = Field(
        min_length=1, description="Локация из candidate_location_ids решения"
    )


class StockValuationProductValueArgs(StrictBaseModel):
    product_id: str = Field(min_length=1, description="Идентификатор товара")
    warehouse_id: str | None = Field(default=None, description="Идентификатор склада")


class StockValuationLayersListArgs(StockPageArgs):
    product_id: str | None = Field(default=None, description="Идентификатор товара")
    warehouse_id: str | None = Field(default=None, description="Идентификатор склада")


__all__ = [
    "StockBarcodeResolveArgs",
    "StockLocationsListArgs",
    "StockMoveApplyDecisionArgs",
    "StockMoveSpecArgs",
    "StockProductCreateArgs",
    "StockPageArgs",
    "StockQuantsListArgs",
    "StockTransferCreateArgs",
    "StockTransferIdArgs",
    "StockTransfersListArgs",
    "StockValuationLayersListArgs",
    "StockValuationProductValueArgs",
    "StockWarehouseIdArgs",
]
