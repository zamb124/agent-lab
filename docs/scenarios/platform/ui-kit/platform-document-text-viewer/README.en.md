# Просмотр текстовых документов

Текстовые файлы — заметки, прайсы, выгрузки — читаются прямо в браузере с аккуратным форматированием.

**Component:** `platform-document-text-viewer`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-document-text-viewer--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-document-text-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-text-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-text-viewer/playwright.spec.py -v
make ui-doc
```
