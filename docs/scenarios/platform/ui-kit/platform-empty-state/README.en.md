# Пустой раздел

Когда в разделе пока ничего нет, платформа не показывает пустоту, а подсказывает, что здесь будет и с чего начать.

**Component:** `platform-empty-state`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-empty-state--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-empty-state--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-empty-state/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-empty-state/playwright.spec.py -v
make ui-doc
```
