# Календарь

Ваши встречи и события в привычном виде календаря на месяц. Дни с событиями отмечены — откройте день, чтобы увидеть подробности.

**Component:** `platform-calendar-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-calendar-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-calendar-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
make ui-doc
```
