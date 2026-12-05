# Меню всех сервисов

Все разделы платформы в одном меню: документы, задачи, склад, магазин, карты — переходите между ними одним нажатием.

**Component:** `platform-service-switcher-sheet`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-service-switcher-sheet--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-service-switcher-sheet--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-service-switcher-sheet/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-service-switcher-sheet/playwright.spec.py -v
make ui-doc
```
