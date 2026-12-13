# Просмотр файла во весь экран

Файл открывается поверх страницы крупным окном — читайте и изучайте, не теряя место, где работали.

**Component:** `platform-file-viewer-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-file-viewer-modal--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-file-viewer-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-viewer-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
make ui-doc
```
