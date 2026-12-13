# Знак вопроса-подсказка

Маленький значок «?» рядом с настройками: наведите — появится короткое объяснение, что делает этот параметр.

**Component:** `platform-help-hint`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-help-hint--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-help-hint--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-help-hint/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-help-hint/playwright.spec.py -v
make ui-doc
```
