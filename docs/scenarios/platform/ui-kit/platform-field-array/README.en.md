# Поле-список

Нужно указать несколько значений — например, список телефонов? Поле-список позволяет добавлять и удалять строки кнопкой.

**Component:** `platform-field-array`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-field-array--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-field-array--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-array/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-array/playwright.spec.py -v
make ui-doc
```
