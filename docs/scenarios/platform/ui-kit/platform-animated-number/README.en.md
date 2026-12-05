# Число с плавной анимацией

Числа на дашбордах и в отчётах не перескакивают резко, а плавно перетекают из одного значения в другое — глазу приятнее, а изменение заметнее.

**Component:** `platform-animated-number`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-animated-number--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-animated-number--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-animated-number/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-animated-number/playwright.spec.py -v
make ui-doc
```
