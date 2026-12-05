# Индикатор загрузки

Пока данные загружаются, вы видите аккуратную анимацию — платформа никогда не оставляет вас гадать, зависло ли что-то.

**Component:** `platform-spinner`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-spinner--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-spinner--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-spinner/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-spinner/playwright.spec.py -v
make ui-doc
```
