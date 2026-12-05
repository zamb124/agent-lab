# Каркас поля формы

Все поля формы построены на одном каркасе: подпись сверху, поле посередине, подсказка и ошибки снизу. Поэтому любая форма выглядит знакомо.

**Component:** `platform-field-shell`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-field-shell--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-field-shell--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-shell/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-shell/playwright.spec.py -v
make ui-doc
```
