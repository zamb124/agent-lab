# Поле связей

Поле для привязки связанных объектов — например, документов к сделке: показывает, что уже связано, и позволяет добавить.

**Component:** `platform-field-external-refs`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-field-external-refs--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-field-external-refs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-external-refs/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-external-refs/playwright.spec.py -v
make ui-doc
```
