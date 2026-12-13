# Выбор даты

Удобный выбор даты и времени: календарик открывается рядом с полем, можно вписать и вручную.

**Component:** `platform-date-picker`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-date-picker--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-date-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-date-picker/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-date-picker/playwright.spec.py -v
make ui-doc
```
