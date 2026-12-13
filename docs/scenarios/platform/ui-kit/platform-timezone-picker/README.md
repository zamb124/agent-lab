# Выбор часового пояса

Чтобы встречи и расписания показывались в вашем времени, выберите свой часовой пояс — поиск по городам помогает.

**Component:** `platform-timezone-picker`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-timezone-picker--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-timezone-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-timezone-picker/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-timezone-picker/playwright.spec.py -v
make ui-doc
```
