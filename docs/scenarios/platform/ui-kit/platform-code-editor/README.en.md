# Редактор кода

Для тех, кто пишет свои сценарии автоматизации: редактор с подсветкой синтаксиса, как в профессиональных инструментах разработки.

**Component:** `platform-code-editor`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-code-editor--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-code-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-code-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-code-editor/playwright.spec.py -v
make ui-doc
```
