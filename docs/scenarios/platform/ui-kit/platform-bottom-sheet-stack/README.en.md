# Стек нижних шторок

Когда из одной шторки открывается вторая, они выстраиваются стопкой: можно вернуться назад шаг за шагом, ничего не потеряв.

**Component:** `platform-bottom-sheet-stack`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-bottom-sheet-stack--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-bottom-sheet-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-bottom-sheet-stack/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-bottom-sheet-stack/playwright.spec.py -v
make ui-doc
```
