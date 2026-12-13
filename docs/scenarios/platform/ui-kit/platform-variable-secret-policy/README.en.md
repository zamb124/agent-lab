# Политика секретов

Ключи и пароли интеграций хранятся как секреты: здесь видно, кто и как может их использовать. Сами значения никогда не показываются.

**Component:** `platform-variable-secret-policy`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-variable-secret-policy--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-variable-secret-policy--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-variable-secret-policy/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-secret-policy/playwright.spec.py -v
make ui-doc
```
