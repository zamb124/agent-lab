# Поле ввода

Все поля форм в платформе единообразны: понятная подпись, подсказка внутри, сообщение об ошибке — формы просто не ошибиться.

**Component:** `platform-field`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-field--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
make ui-doc
```
