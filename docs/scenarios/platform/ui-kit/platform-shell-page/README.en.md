# Страница платформы

Каркас любой страницы: шапка, боковая панель, содержимое. Если адрес не найден, вы увидите понятную страницу 404 с кнопкой домой.

**Component:** `platform-shell-page`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-shell-page--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-shell-page--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-shell-page/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-shell-page/playwright.spec.py -v
make ui-doc
```
