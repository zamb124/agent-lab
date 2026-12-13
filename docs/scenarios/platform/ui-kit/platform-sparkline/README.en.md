# График-линия тренда

Крошечный график-линия прямо в карточке показателя: тренд вверх или вниз виден мгновенно.

**Component:** `platform-sparkline`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-sparkline--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-sparkline--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sparkline/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sparkline/playwright.spec.py -v
make ui-doc
```
