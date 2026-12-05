# Значок задачи

Компактный значок статуса задачи: в работе, сделано, ждёт — цвет и текст понятны с первого взгляда.

**Component:** `platform-work-item-badge`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-work-item-badge--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-work-item-badge--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-work-item-badge/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-work-item-badge/playwright.spec.py -v
make ui-doc
```
