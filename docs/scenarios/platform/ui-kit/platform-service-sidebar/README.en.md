# Боковая панель сервиса

Слева — панель разделов текущего сервиса: документы, настройки, отчёты. Всё структурировано и всегда под рукой.

**Component:** `platform-service-sidebar`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-service-sidebar--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-service-sidebar--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-service-sidebar/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-service-sidebar/playwright.spec.py -v
make ui-doc
```
