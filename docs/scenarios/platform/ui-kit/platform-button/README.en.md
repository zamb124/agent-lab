# Кнопка

Все кнопки в платформе выглядят и ведут себя одинаково: главная — фиолетовая, опасное действие — красное, второстепенные — спокойные. Вы всегда понимаете, что произойдёт по нажатию.

**Component:** `platform-button`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-button--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-button--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-button/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-button/playwright.spec.py -v
make ui-doc
```
