# Окно выбора файла

Загрузить файл просто: перетащите его в окно или выберите на компьютере. Можно вставить и ссылку на файл.

**Component:** `platform-file-picker-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-file-picker-modal--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-file-picker-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-picker-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
make ui-doc
```
