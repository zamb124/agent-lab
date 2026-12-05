# Превью задачи

Наведите на упоминание задачи — увидите её суть во всплывающей карточке, не открывая.

**Component:** `platform-work-item-preview`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-work-item-preview--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-work-item-preview--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-work-item-preview/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-work-item-preview/playwright.spec.py -v
make ui-doc
```
