# Блок пользователя

Ваше имя и аватар в углу экрана: нажмите — откроются профиль и выход из системы.

**Component:** `platform-user`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-user--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-user--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-user/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-user/playwright.spec.py -v
make ui-doc
```
