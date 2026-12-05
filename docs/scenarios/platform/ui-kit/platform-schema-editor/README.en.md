# Редактор структуры

Настройка полей своих сущностей: какие поля есть у клиента или товара, какого они типа — всё редактируется наглядно.

**Component:** `platform-schema-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-schema-editor--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-schema-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-schema-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-schema-editor/playwright.spec.py -v
make ui-doc
```
