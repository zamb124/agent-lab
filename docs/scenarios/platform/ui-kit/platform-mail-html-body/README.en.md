# Письмо в чате

Письма из вашей почты отображаются прямо в переписке с сохранением форматирования — таблицы, ссылки и выделения читаются как в оригинале.

**Component:** `platform-mail-html-body`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-mail-html-body--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-mail-html-body--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-mail-html-body/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-mail-html-body/playwright.spec.py -v
make ui-doc
```
