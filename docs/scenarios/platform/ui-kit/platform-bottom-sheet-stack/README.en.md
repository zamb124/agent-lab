# Стек нижних шторок

Когда из одной шторки открывается вторая, они выстраиваются стопкой: можно вернуться назад шаг за шагом, ничего не потеряв.

**Component:** `platform-bottom-sheet-stack`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-bottom-sheet-stack--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-bottom-sheet-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-sheet-stack/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet-stack/playwright.spec.py -v
make ui-doc
```
