# Переключатель разделов

Переключение между двумя-тремя видами — например, «список / плитка» — одной аккуратной полосой сегментов.

**Component:** `platform-segmented-control`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-segmented-control--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-segmented-control--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-segmented-control/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-segmented-control/playwright.spec.py -v
make ui-doc
```
