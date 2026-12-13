# Расписание автоматики

Когда автоматизация должна запускаться по расписанию — например, отчёт каждый понедельник в 9:00 — здесь это настраивается понятными словами.

**Component:** `platform-cron-field`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-cron-field--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-cron-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-cron-field/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-cron-field/playwright.spec.py -v
make ui-doc
```
