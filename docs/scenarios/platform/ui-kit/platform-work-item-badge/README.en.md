# Значок задачи

Компактный значок статуса задачи: в работе, сделано, ждёт — цвет и текст понятны с первого взгляда.

**Component:** `platform-work-item-badge`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-work-item-badge--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-work-item-badge--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-badge/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-badge/playwright.spec.py -v
make ui-doc
```
