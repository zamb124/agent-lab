# Выбор даты

Удобный выбор даты и времени: календарик открывается рядом с полем, можно вписать и вручную.

**Component:** `platform-date-picker`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-date-picker--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-date-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-date-picker/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-date-picker/playwright.spec.py -v
make ui-doc
```
