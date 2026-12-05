# Выбор даты

Удобный выбор даты и времени: календарик открывается рядом с полем, можно вписать и вручную.

**Component:** `platform-date-picker`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-date-picker--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-date-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-date-picker/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-date-picker/playwright.spec.py -v
make ui-doc
```
