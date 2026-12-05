# Стопка окон

Если из одного окна открывается другое, они выстраиваются стопкой: верхнее активно, остальные ждут за полупрозрачной шторкой. Закроете верхнее — вернётесь к предыдущему.

**Component:** `platform-modal-stack`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-modal-stack--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-modal-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-modal-stack/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-modal-stack/playwright.spec.py -v
make ui-doc
```
