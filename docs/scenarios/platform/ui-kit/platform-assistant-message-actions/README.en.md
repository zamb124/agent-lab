# Действия с ответом ассистента

Под каждым ответом ассистента есть кнопки: озвучить текст голосом, скопировать или попросить исправить. Наведите на ответ — и они появятся.

**Component:** `platform-assistant-message-actions`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-assistant-message-actions--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-assistant-message-actions--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-assistant-message-actions/playwright.spec.py -v
make ui-doc
```
