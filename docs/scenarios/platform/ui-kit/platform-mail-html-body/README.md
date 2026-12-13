# Письмо в чате

Письма из вашей почты отображаются прямо в переписке с сохранением форматирования — таблицы, ссылки и выделения читаются как в оригинале.

**Component:** `platform-mail-html-body`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-mail-html-body--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-mail-html-body--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-mail-html-body/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-html-body/playwright.spec.py -v
make ui-doc
```
