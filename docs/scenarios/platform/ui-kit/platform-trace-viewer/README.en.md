# Цепочка операций

Для диагностики поддержкой: вся цепочка действий системы по вашему запросу — видно, где и сколько времени занял каждый шаг.

**Component:** `platform-trace-viewer`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-trace-viewer--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-trace-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-trace-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-trace-viewer/playwright.spec.py -v
make ui-doc
```
