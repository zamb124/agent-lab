# Стопка окон

Если из одного окна открывается другое, они выстраиваются стопкой: верхнее активно, остальные ждут за полупрозрачной шторкой. Закроете верхнее — вернётесь к предыдущему.

**Component:** `platform-modal-stack`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-modal-stack--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-modal-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-modal-stack/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-modal-stack/playwright.spec.py -v
make ui-doc
```
