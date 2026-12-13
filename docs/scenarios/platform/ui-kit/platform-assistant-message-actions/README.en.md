# Действия с ответом ассистента

Под каждым ответом ассистента есть кнопки: озвучить текст голосом, скопировать или попросить исправить. Наведите на ответ — и они появятся.

**Component:** `platform-assistant-message-actions`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-assistant-message-actions--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-assistant-message-actions--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-assistant-message-actions/playwright.spec.py -v
make ui-doc
```
