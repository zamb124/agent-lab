# Панель адресов и зон

Адреса точек и зоны обслуживания на карте: редактируйте границы зон доставки прямо на карте.

**Component:** `platform-zone-address-panel`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-zone-address-panel--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-zone-address-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-zone-address-panel/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-zone-address-panel/playwright.spec.py -v
make ui-doc
```
