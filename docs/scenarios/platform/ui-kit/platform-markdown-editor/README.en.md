# Редактор заметок

Пишите документы и заметки с форматированием: заголовки, списки, выделение — результат виден сразу.

**Component:** `platform-markdown-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-markdown-editor--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-markdown-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-markdown-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-markdown-editor/playwright.spec.py -v
make ui-doc
```
