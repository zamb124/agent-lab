# Поле ввода

Все поля форм в платформе единообразны: понятная подпись, подсказка внутри, сообщение об ошибке — формы просто не ошибиться.

**Component:** `platform-field`  
**Variant:** `default`

## Шаг 1. Введите название

При вводе подпись остаётся видимой над значением. Рамка показывает фокус.

![Step 1](platform-field--01-default-visible.png)

## Шаг 2. Проверьте подсказку об ошибке

Под полем отображается причина ошибки. Сообщение доступно программе экранного доступа.

![Step 2](platform-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
make ui-doc
```
