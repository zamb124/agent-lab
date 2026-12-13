# Нижняя навигация на телефоне

На телефоне внизу экрана всегда под большим пальцем плавает панель с главными разделами — не нужно тянуться наверх.

**Component:** `platform-bottom-nav`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-bottom-nav--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-bottom-nav--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-nav/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-nav/playwright.spec.py -v
make ui-doc
```
