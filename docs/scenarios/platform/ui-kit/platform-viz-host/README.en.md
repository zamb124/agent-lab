# Визуализации данных

Готовые визуализации — схемы, графы, диаграммы — из ваших данных, строятся автоматически.

**Component:** `platform-viz-host`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-viz-host--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-viz-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-viz-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-viz-host/playwright.spec.py -v
make ui-doc
```
