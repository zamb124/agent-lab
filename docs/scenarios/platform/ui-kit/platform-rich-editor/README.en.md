# Визуальный редактор

Редактор с кнопками форматирования — жирный, курсив, списки — как в привычных текстовых редакторах.

**Component:** `platform-rich-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-rich-editor--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-rich-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-rich-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-rich-editor/playwright.spec.py -v
make ui-doc
```
