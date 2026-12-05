# Островок контента

Информация группируется в аккуратные карточки-«островки» с закруглениями и тенями — страница читается легко.

**Component:** `platform-island`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-island--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-island--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-island/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-island/playwright.spec.py -v
make ui-doc
```
