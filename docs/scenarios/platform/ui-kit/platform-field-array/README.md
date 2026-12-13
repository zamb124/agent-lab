# Поле-список

Нужно указать несколько значений — например, список телефонов? Поле-список позволяет добавлять и удалять строки кнопкой.

**Component:** `platform-field-array`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-field-array--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-field-array--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-array/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-array/playwright.spec.py -v
make ui-doc
```
