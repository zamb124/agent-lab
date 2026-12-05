# Настройки модели ИИ

Для настройки агентов: выбор модели, температуры и лимитов — всё в понятной форме, без ручного редактирования конфигов.

**Component:** `platform-llm-config-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-llm-config-editor--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-llm-config-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-llm-config-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-llm-config-editor/playwright.spec.py -v
make ui-doc
```
