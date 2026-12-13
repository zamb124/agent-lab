# Окно просмотра документа

Любой документ открывается в удобном окне просмотра: платформа сама выбирает лучший способ показать — текст, таблицу, картинку или офисный редактор.

**Component:** `platform-document-viewer-host`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-document-viewer-host--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-document-viewer-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-document-viewer-host/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-viewer-host/playwright.spec.py -v
make ui-doc
```
