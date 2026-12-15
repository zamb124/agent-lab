"""Документационный сценарий Stock: оценка запасов.

«Оценка» — журнал стоимостных слоёв: каждый приход пишет слой с ценой,
списания читают слои в порядке метода оценки (fifo). Сценарий показывает,
как документ превращается в деньги на складе.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.stock_e2e_helpers import (
    stock_e2e_nav,
    stock_e2e_op,
    stock_e2e_open,
    stock_e2e_open_transfer,
    stock_e2e_transfer_action,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.mark.scenario(
    service="stock",
    tag="valuation",
    doc_slug="valuation-report",
    title="Оценка запасов: во сколько обходится склад",
    title_en="Stock valuation: what the warehouse is worth",
    description=(
        "**Для чего:** «Оценка» показывает запасы в деньгах: каждый приход "
        "записывает слой с количеством и ценой, списания забирают слои по "
        "методу оценки товара.\n\n"
        "**Какие проблемы решает:** вы увидите, где искать стоимость "
        "остатков, откуда берётся цена в учёте и почему два прихода по "
        "разной цене — это два разных слоя.\n\n"
        "**Результат:** в журнале оценки видны слои прихода с ценами — "
        "стоимость склада прозрачна."
    ),
    description_en=(
        "**Purpose:** «Valuation» shows stock in money terms: every "
        "receipt writes a layer with quantity and price, and issues "
        "consume layers in the product's valuation order.\n\n"
        "**Problems solved:** you will learn where to find the value of "
        "on-hand stock, where the accounting price comes from and why two "
        "receipts at different prices are two separate layers.\n\n"
        "**Result:** the valuation journal shows inbound layers with "
        "prices — the warehouse's value is transparent."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_valuation_report(
    scenario: ScenarioRecorder,
    stock_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await stock_e2e_open(page, stock_ui)

    warehouse_code = f"0-{unique_id[:8].upper()}"
    warehouse = await stock_e2e_op(
        page,
        "stock/warehouse_create", "stock/warehouse_create/requested",
        {"code": warehouse_code, "name": f"Склад {unique_id[:4]}"},
    )
    warehouse_id = warehouse["warehouse_id"]

    uoms = await stock_e2e_op(page, "stock/uoms_list", "stock/uoms_list/requested")
    uom_id = next(u["uom_id"] for u in uoms["items"] if u["name"] == "Units")
    product_name = f"Какао {unique_id[:4]}"
    product = await stock_e2e_op(
        page,
        "stock/product_create", "stock/product_create/requested",
        {
            "name": product_name,
            "sku": f"CCAO-{unique_id[:6]}",
            "uom_id": uom_id,
            "valuation_method": "fifo",
            "standard_price": "0",
            "tracking": "none",
            "is_storable": True,
        },
    )
    product_id = product["product_id"]

    op_types = await stock_e2e_op(
        page,
        "stock/operation_types_list", "stock/operation_types_list/requested",
        {"warehouse_id": warehouse_id},
    )
    op_in = next(op["operation_type_id"] for op in op_types["items"] if op["code"] == "incoming")

    # Два прихода по разной цене — два слоя в оценке.
    transfer_ids: list[str] = []
    for qty, price in (("10", "200"), ("6", "260")):
        transfer = await stock_e2e_op(
            page,
            "stock/transfer_create", "stock/transfer_create/requested",
            {
                "warehouse_id": warehouse_id,
                "operation_type_id": op_in,
                "moves": [
                    {
                        "product_id": product_id,
                        "product_qty": qty,
                        "uom_id": uom_id,
                        "unit_price": price,
                    }
                ],
            },
        )
        transfer_ids.append(transfer["transfer_id"])

    await stock_e2e_nav(page, 'stock_transfers', page_selector="stock-transfers-page")
    for transfer_id in transfer_ids:
        await stock_e2e_open_transfer(page, transfer_id)
        await stock_e2e_transfer_action(page, 0, "stock/transfer_confirm", "assigned")
        await stock_e2e_transfer_action(page, 2, "stock/transfer_validate", "done")
        await stock_e2e_nav(page, 'stock_transfers', page_selector="stock-transfers-page")

    await stock_e2e_nav(page, 'stock_valuation', page_selector="stock-valuation-page")
    report_row = page.locator("stock-valuation-page tr.row", has_text=product_name)
    await expect(report_row).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте отчёт об оценке",
        page,
        focus=report_row,
        screenshot_name="valued-product-found",
        label_en="Open the valuation report",
        details=(
            (
                "В меню «Оценка» выберите «Отчёт». В таблице указаны количество и стоимость остатка по "
                "каждому товару."
            )
        ),
        details_en=(
            "Choose Valuation and then Report. Each row shows the quantity on hand and its value."
        ),
    )
    await scenario.step(
        "Найдите какао в отчёте",
        page,
        focus=None,
        screenshot_name="valuation-report",
        label_en="Find cocoa in the report",
        details=(
            (
                "В строке «Какао» должно быть 16 единиц на сумму 3 560. Чтобы проверить расчёт, посмотрите "
                "цены обеих поставок."
            )
        ),
        details_en=(
            (
                "The Cocoa row should show 16 units worth 3,560. Compare the two receipt prices to verify the "
                "total."
            )
        ),
    )

    await report_row.click()
    await expect(page.locator("stock-valuation-journal-page")).to_be_visible(timeout=15_000)
    rows = page.locator("stock-valuation-journal-page table tbody tr", has_text=product_name)
    await expect(rows).to_have_count(2, timeout=15_000)
    await scenario.step(
        "Откройте проводки товара",
        page,
        focus=rows.first,
        screenshot_name="valuation-layers-visible",
        label_en="Open the product entries",
        details=(
            "Нажмите строку товара. Журнал показывает отдельную запись для "
            "каждого прихода, поэтому цены двух поставок не смешиваются."
        ),
        details_en=(
            "Click the product row. The journal shows a separate entry for each "
            "receipt, so prices from two deliveries remain distinct."
        ),
    )
    await scenario.step(
        "Сверьте сумму двух поставок",
        page,
        focus=None,
        screenshot_name="valuation-journal",
        label_en="Verify the two receipts",
        details=(
            (
                (
                    "**Демонстрация результата.** В журнале две записи о поступлении какао. Десять единиц по 200 "
                    "стоят 2 000, ещё шесть по 260 стоят 1 560.\n"
                    "\n"
                    "**Итог.** Сумма поставок равна 3 560. Сравните её с суммой в строке «Какао» в отчёте."
                )
            )
        ),
        details_en=(
            (
                (
                    "**Result demonstration.** The journal lists two cocoa receipts. Ten units at 200 cost 2,000 "
                    "and six at 260 cost 1,560.\n"
                    "\n"
                    "**Summary.** The two receipts add up to 3,560. Compare this with the Cocoa row in the "
                    "report."
                )
            )
        ),
    )
