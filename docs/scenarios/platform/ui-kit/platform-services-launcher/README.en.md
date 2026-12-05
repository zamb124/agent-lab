# Запуск сервисов

Плитка всех сервисов платформы с узнаваемыми иконками — как экран приложений на телефоне.

**Component:** `platform-services-launcher`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-services-launcher--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-services-launcher--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-services-launcher/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-services-launcher/playwright.spec.py -v
make ui-doc
```
