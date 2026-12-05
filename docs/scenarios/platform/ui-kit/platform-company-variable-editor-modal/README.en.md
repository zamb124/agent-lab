# Редактор переменной компании

Переменные — это настройки вашей компании: реквизиты, шаблоны, ключи. В этом окне их удобно добавлять и менять.

**Component:** `platform-company-variable-editor-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-company-variable-editor-modal--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-company-variable-editor-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-company-variable-editor-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-company-variable-editor-modal/playwright.spec.py -v
make ui-doc
```
