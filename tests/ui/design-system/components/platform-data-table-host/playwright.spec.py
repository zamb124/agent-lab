"""Playwright L2 visual documentation for platform-data-table-host."""

from __future__ import annotations

import pytest

from tests.ui.browser_auth import add_auth_token_cookie
from tests.ui.design_system_doc import ComponentDocRecorder

_DEMO_COLUMNS = [
    {"name": "product", "column_type": "text"},
    {"name": "category", "column_type": "text"},
    {"name": "price", "column_type": "integer"},
    {"name": "stock", "column_type": "integer"},
]

_DEMO_ROWS = [
    {"product": "Кофе зерновой «Эфиопия» 250 г", "category": "Напитки", "price": 890, "stock": 42},
    {"product": "Чай зелёный «Сенча» 100 г", "category": "Напитки", "price": 540, "stock": 18},
    {"product": "Шоколад тёмный 85%", "category": "Сладости", "price": 320, "stock": 77},
    {"product": "Мёд липовый 500 г", "category": "Бакалея", "price": 650, "stock": 12},
    {"product": "Орех кешью жареный 200 г", "category": "Снеки", "price": 410, "stock": 55},
    {"product": "Паста из фундука 180 г", "category": "Сладости", "price": 480, "stock": 9},
    {"product": "Кофе молотый «Колумбия» 250 г", "category": "Напитки", "price": 760, "stock": 31},
]


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-data-table-host",
    variant="default",
    doc_slug="platform-data-table-host",
    title="Таблица данных",
    description="Большие таблицы — остатки, прайсы, реестры — открываются быстрой таблицей с поиском и фильтрами по колонкам, как в привычных электронных таблицах.",
)
@pytest.mark.asyncio
async def test_platform_data_table_host_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
    office_client_http,
    auth_headers_system: dict[str, str],
    auth_token_system: str,
    unique_id: str,
) -> None:
    # Реальная таблица через тот же API, что и приложение: файл-реестр
    # создаётся в Documents и читается компонентом построчно.
    created = await office_client_http.post(
        "/documents/api/v1/data-tables",
        headers=auth_headers_system,
        json={
            "original_name": f"ui-kit-price-{unique_id}.sqlite",
            "scope": "office_document",
            "tables": [
                {
                    "name": "price",
                    "columns": _DEMO_COLUMNS,
                }
            ],
        },
    )
    assert created.status_code == 200, created.text
    file_id = created.json()["file_id"]

    inserted = await office_client_http.post(
        f"/documents/api/v1/data-tables/{file_id}/tables/price/rows",
        headers=auth_headers_system,
        json={"rows": _DEMO_ROWS},
    )
    assert inserted.status_code == 200, inserted.text

    # Сессия пользователя — как в приложении: auth_token cookie, компонент
    # ходит в API под компанией пользователя.
    await add_auth_token_cookie(ui_kit_page.page.context, auth_token_system)

    await ui_kit_page.load("platform-data-table-host", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()

    # Host-приложение биндит fileId динамически — каноничный интерфейс
    # компонента: реактивное свойство запускает загрузку схемы и строк.
    await ui_kit_page.page.evaluate(
        """([component, fileId]) => {
            const el = document.querySelector(component);
            if (!el) throw new Error("component not mounted");
            el.fileId = fileId;
        }""",
        ["platform-data-table-host", file_id],
    )
    await ui_kit_page.page.wait_for_function(
        """(component) => {
            const el = document.querySelector(component);
            if (!el || !el.shadowRoot) return false;
            return el.shadowRoot.querySelectorAll('[role="row"], tr, .row').length > 1;
        }""",
        arg="platform-data-table-host",
        timeout=20_000,
    )

    await component_doc.step(
        "Откройте таблицу данных",
        page=ui_kit_page.page,
        label_en="Open the data table",
        screenshot_name="default-visible",
        focus=None,
        details=(
            "Приложение открывает файл таблицы — компонент загружает схему "
            "и первые строки с сервера. Здесь — живой прайс-лист магазина."
        ),
        details_en=(
            "The application opens a table file — the component loads the schema "
            "and first rows from the server. Here — a live store price list."
        ),
    )
    await component_doc.step(
        "Проверьте визуальный результат",
        page=ui_kit_page.page,
        label_en="Verify the visual result",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details=(
            "Строки и колонки читаются с сервера постранично — таблица остаётся "
            "быстрой даже на миллионах записей. Поиск и фильтры — в шапке колонок."
        ),
        details_en=(
            "Rows and columns are paged from the server — the table stays fast "
            "even on millions of records. Search and filters live in column headers."
        ),
    )
