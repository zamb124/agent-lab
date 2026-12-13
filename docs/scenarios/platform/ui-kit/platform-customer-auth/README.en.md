# Вход покупателя по телефону

Ваши покупатели входят в магазин по номеру телефона: ввели номер, получили код в SMS, подтвердили — и всё, без паролей.

**Component:** `platform-customer-auth`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-customer-auth--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-customer-auth--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-customer-auth/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-customer-auth/playwright.spec.py -v
make ui-doc
```
