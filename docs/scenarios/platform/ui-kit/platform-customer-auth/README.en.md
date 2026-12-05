# Вход покупателя по телефону

Ваши покупатели входят в магазин по номеру телефона: ввели номер, получили код в SMS, подтвердили — и всё, без паролей.

**Component:** `platform-customer-auth`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-customer-auth--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-customer-auth--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-customer-auth/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-customer-auth/playwright.spec.py -v
make ui-doc
```
