# Выбор цвета

Настройте цвет раздела или метки: палитра готовых цветов — один клик, без кодов и значений.

**Component:** `platform-palette-color-picker`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-palette-color-picker--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-palette-color-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-palette-color-picker/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-palette-color-picker/playwright.spec.py -v
make ui-doc
```
