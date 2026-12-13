---
name: warehouse-operations
description: Warehouse stock, product availability, transfers, barcode resolution, valuation and movement decisions.
allowed-tools: stock_barcode_resolve stock_locations_list stock_move_apply_decision stock_products_create stock_products_list stock_quants_list stock_transfers_assign stock_transfers_cancel stock_transfers_confirm stock_transfers_create stock_transfers_list stock_transfers_validate stock_valuation_layers_list stock_valuation_product_value stock_warehouse_pulse
---

# Warehouse Operations

1. Start with the warehouse pulse, then resolve the product, warehouse, location and units from the service. Distinguish available, reserved and physical stock.
2. For valuation include the product, layer, currency and observation time when available. Never infer a movement from price alone.
3. For a requested change show the user the affected lines, quantities and locations. Confirm the exact operation before applying it. Inspect the transfer state before each transition. Ask the user to resolve partial or backorder decisions.
4. Read the transfer and affected balances again. Report partial completion and never blindly replay a change.
