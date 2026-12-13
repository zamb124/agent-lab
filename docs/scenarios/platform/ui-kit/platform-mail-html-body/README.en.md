# Письмо в чате

Письма из вашей почты отображаются прямо в переписке с сохранением форматирования — таблицы, ссылки и выделения читаются как в оригинале.

**Component:** `platform-mail-html-body`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-mail-html-body--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-mail-html-body--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-mail-html-body/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-html-body/playwright.spec.py -v
make ui-doc
```
