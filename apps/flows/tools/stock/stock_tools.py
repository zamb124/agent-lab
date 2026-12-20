"""Инструменты складского учёта. Sandbox вызывает команды сервиса Stock.

Tag: stock. Пишущие инструменты идут только через команды сервиса
(REST-зеркала `stock/<entity>/<verb>_requested`); прямой записи в quant/слои
из tools нет — единственный писатель остатка `StockMoveEngine`, стоимости —
`ValuationService`.
"""

from __future__ import annotations

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.clients.stock_models import (
    StockBarcodeResolveArgs,
    StockLocationsListArgs,
    StockMoveApplyDecisionArgs,
    StockPageArgs,
    StockProductCreateArgs,
    StockQuantsListArgs,
    StockTransferCreateArgs,
    StockTransferIdArgs,
    StockTransfersListArgs,
    StockValuationLayersListArgs,
    StockValuationProductValueArgs,
    StockWarehouseIdArgs,
)

_TAGS = ["stock"]
_PERM = list(STANDARD_USER_TOOL_GROUPS)


stock_warehouse_pulse = sandbox_tool(
    name="stock_warehouse_pulse",
    description=(
        "Warehouse pulse: transfers by state, stock quants with value/avg_cost, "
        "linked work items. Use to answer 'what is happening on warehouse X'."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockWarehouseIdArgs,
    effects=["read"],
)


stock_quants_list = sandbox_tool(
    name="stock_quants_list",
    description=(
        "Lists stock quants (on-hand projection). Filter by location_id and/or "
        "product_id. Each item has quantity, reserved_quantity, available."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockQuantsListArgs,
    effects=["read"],
)


stock_products_list = sandbox_tool(
    name="stock_products_list",
    description="Lists stock products (SKU + valuation_method).",
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockPageArgs,
    effects=["read"],
)


stock_products_create = sandbox_tool(
    name="stock_products_create",
    description=(
        "Creates a stock product. valuation_method is "
        "required: standard | average | fifo | unvalued."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockProductCreateArgs,
    effects=["create"],
    confirmation_floor="preview",
)


stock_locations_list = sandbox_tool(
    name="stock_locations_list",
    description=(
        "Lists stock locations (tree, usage: view|internal|supplier|customer|"
        "inventory|production|transit). Filter by warehouse_id."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockLocationsListArgs,
    effects=["read"],
)


stock_transfers_list = sandbox_tool(
    name="stock_transfers_list",
    description=(
        "Lists stock transfers (documents grouping moves). Filter by warehouse_id and/or state."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockTransfersListArgs,
    effects=["read"],
)


stock_transfers_create = sandbox_tool(
    name="stock_transfers_create",
    description=(
        "Creates a stock transfer (draft) with move specs. Receipt = supplier->"
        "internal, shipment = internal->customer, per operation_type defaults."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockTransferCreateArgs,
    effects=["create"],
    confirmation_floor="preview",
)


stock_transfers_confirm = sandbox_tool(
    name="stock_transfers_confirm",
    description="Confirms a draft transfer (moves draft->confirmed).",
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockTransferIdArgs,
    effects=["update"],
    confirmation_floor="approval",
)


stock_transfers_assign = sandbox_tool(
    name="stock_transfers_assign",
    description=(
        "Runs reservation/putaway for a confirmed transfer (moves -> assigned/partially_available)."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockTransferIdArgs,
    effects=["update"],
    confirmation_floor="approval",
)


stock_transfers_validate = sandbox_tool(
    name="stock_transfers_validate",
    description=(
        "Validates an assigned transfer: applies quants + valuation layers "
        "atomically (moves -> done, creates backorder on partial)."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockTransferIdArgs,
    effects=["update"],
    confirmation_floor="approval",
)


stock_transfers_cancel = sandbox_tool(
    name="stock_transfers_cancel",
    description="Cancels a transfer (releases reservations).",
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockTransferIdArgs,
    effects=["update"],
    confirmation_floor="approval",
)


stock_barcode_resolve = sandbox_tool(
    name="stock_barcode_resolve",
    description=(
        "Resolves a barcode to its entity (product|packaging|location|"
        "container|lot|transfer|resource) via the stock barcode index and "
        "GS1 semantics."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockBarcodeResolveArgs,
    effects=["read"],
)


stock_move_apply_decision = sandbox_tool(
    name="stock_move_apply_decision",
    description=(
        "Applies a putaway decision: sets move destination to a location from "
        "the suggested candidate_location_ids."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockMoveApplyDecisionArgs,
    effects=["update"],
    confirmation_floor="approval",
)


stock_valuation_product_value = sandbox_tool(
    name="stock_valuation_product_value",
    description=(
        "Current stock value for a product: quantity, value, avg_cost (optionally per warehouse)."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockValuationProductValueArgs,
    effects=["read"],
)


stock_valuation_layers_list = sandbox_tool(
    name="stock_valuation_layers_list",
    description=(
        "Lists stock valuation layers (append-only audit journal): entry_no, "
        "entry_kind, quantity, unit_cost, value, qty_after/value_after."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=StockValuationLayersListArgs,
    effects=["read"],
)
