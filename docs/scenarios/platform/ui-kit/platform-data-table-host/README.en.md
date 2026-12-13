# Таблица данных

Большие таблицы — остатки, прайсы, реестры — открываются быстрой таблицей с поиском и фильтрами по колонкам, как в привычных электронных таблицах.

**Component:** `platform-data-table-host`  
**Variant:** `default`

## Step 1. Open the data table

The application opens a table file — the component loads the schema and first rows from the server. Here — a live store price list.

![Step 1](platform-data-table-host--01-default-visible.png)

## Step 2. Verify the visual result

Rows and columns are paged from the server — the table stays fast even on millions of records. Search and filters live in column headers.

![Step 2](platform-data-table-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-data-table-host/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-data-table-host/playwright.spec.py -v
make ui-doc
```
