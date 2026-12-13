# Список переменных компании

Все настройки компании одним списком: что задано, где используется. Поиск помогает быстро найти нужную переменную.

**Component:** `platform-company-variables-panel`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-company-variables-panel--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-company-variables-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-company-variables-panel/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-company-variables-panel/playwright.spec.py -v
make ui-doc
```
