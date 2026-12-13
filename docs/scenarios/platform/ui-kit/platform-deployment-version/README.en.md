# Версия платформы

Внизу страницы видно текущую версию платформы — полезно, когда пишете в поддержку: мы сразу поймём, с какой версией вы работаете.

**Component:** `platform-deployment-version`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-deployment-version--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-deployment-version--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-deployment-version/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-deployment-version/playwright.spec.py -v
make ui-doc
```
