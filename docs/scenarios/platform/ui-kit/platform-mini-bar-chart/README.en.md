# Мини-график столбцов

Компактный график прямо в строке таблицы или карточке — динамика видна, не открывая отчёт.

**Component:** `platform-mini-bar-chart`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-mini-bar-chart--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-mini-bar-chart--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-mini-bar-chart/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-mini-bar-chart/playwright.spec.py -v
make ui-doc
```
