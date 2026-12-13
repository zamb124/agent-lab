# Поле ввода

Все поля форм в платформе единообразны: понятная подпись, подсказка внутри, сообщение об ошибке — формы просто не ошибиться.

**Component:** `platform-field`  
**Variant:** `default`

## Step 1. Enter a name

The label stays visible above the typed value. The outline indicates focus.

![Step 1](platform-field--01-default-visible.png)

## Step 2. Read the validation message

The reason appears below the field and is available to screen readers.

![Step 2](platform-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
make ui-doc
```
