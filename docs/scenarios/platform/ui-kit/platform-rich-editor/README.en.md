# Визуальный редактор

Редактор с кнопками форматирования — жирный, курсив, списки — как в привычных текстовых редакторах.

**Component:** `platform-rich-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-rich-editor--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-rich-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-rich-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-rich-editor/playwright.spec.py -v
make ui-doc
```
