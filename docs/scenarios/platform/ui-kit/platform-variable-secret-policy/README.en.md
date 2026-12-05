# Политика секретов

Ключи и пароли интеграций хранятся как секреты: здесь видно, кто и как может их использовать. Сами значения никогда не показываются.

**Component:** `platform-variable-secret-policy`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-variable-secret-policy--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-variable-secret-policy--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-variable-secret-policy/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-variable-secret-policy/playwright.spec.py -v
make ui-doc
```
