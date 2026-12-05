# Детали операции

Технические подробности каждой операции для диагностики: поддержка увидит, что именно происходило внутри.

**Component:** `platform-span-attributes-viewer`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-span-attributes-viewer--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-span-attributes-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-span-attributes-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-span-attributes-viewer/playwright.spec.py -v
make ui-doc
```
