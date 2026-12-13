# Контекст агента

Здесь задаётся, что агент знает о вашей компании: инструкции, регламенты, тон общения — редактируется как обычный текст.

**Component:** `platform-llm-context-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-llm-context-editor--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-llm-context-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-llm-context-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-llm-context-editor/playwright.spec.py -v
make ui-doc
```
