# Поле с переменными

В текст можно вставлять переменные — например, имя клиента подставится само. Поле подсказывает доступные переменные.

**Component:** `platform-variable-input`\
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-variable-input--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-variable-input--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-variable-input/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-input/playwright.spec.py -v
make ui-doc
```
