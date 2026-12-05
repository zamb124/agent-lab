# Нижняя шторка

На телефоне дополнительные действия открываются удобной шторкой снизу экрана — её можно потянуть и смахнуть, как в современных мобильных приложениях.

**Component:** `platform-bottom-sheet`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-bottom-sheet--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-bottom-sheet--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-bottom-sheet/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-bottom-sheet/playwright.spec.py -v
make ui-doc
```
