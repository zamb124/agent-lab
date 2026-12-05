# Просмотр файла во весь экран

Файл открывается поверх страницы крупным окном — читайте и изучайте, не теряя место, где работали.

**Component:** `platform-file-viewer-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-file-viewer-modal--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-file-viewer-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-viewer-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
make ui-doc
```
