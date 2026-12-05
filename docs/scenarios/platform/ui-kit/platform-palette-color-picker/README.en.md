# Выбор цвета

Настройте цвет раздела или метки: палитра готовых цветов — один клик, без кодов и значений.

**Component:** `platform-palette-color-picker`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-palette-color-picker--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-palette-color-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-palette-color-picker/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-palette-color-picker/playwright.spec.py -v
make ui-doc
```
