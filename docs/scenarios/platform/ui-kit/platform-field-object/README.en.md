# Поле объекта

Для сложных значений из нескольких полей — например, адреса — группа полей собирается в один аккуратный блок.

**Component:** `platform-field-object`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-field-object--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-field-object--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-object/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-object/playwright.spec.py -v
make ui-doc
```
