# Окно просмотра документа

Любой документ открывается в удобном окне просмотра: платформа сама выбирает лучший способ показать — текст, таблицу, картинку или офисный редактор.

**Component:** `platform-document-viewer-host`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-document-viewer-host--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-document-viewer-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-viewer-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-viewer-host/playwright.spec.py -v
make ui-doc
```
