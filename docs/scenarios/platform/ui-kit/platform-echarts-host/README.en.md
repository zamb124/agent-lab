# Графики и диаграммы

Показатели бизнеса наглядно: графики продаж, столбики заказов, динамика по дням. Наведите курсор — увидите точные цифры.

**Component:** `platform-echarts-host`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-echarts-host--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-echarts-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-echarts-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-echarts-host/playwright.spec.py -v
make ui-doc
```
