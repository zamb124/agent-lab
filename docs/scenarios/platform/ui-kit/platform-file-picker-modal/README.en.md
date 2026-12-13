# Окно выбора файла

Загрузить файл просто: перетащите его в окно или выберите на компьютере. Можно вставить и ссылку на файл.

**Component:** `platform-file-picker-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-file-picker-modal--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-file-picker-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
make ui-doc
```
