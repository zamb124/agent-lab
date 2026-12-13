# Редактор структуры

Настройка полей своих сущностей: какие поля есть у клиента или товара, какого они типа — всё редактируется наглядно.

**Component:** `platform-schema-editor`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-schema-editor--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-schema-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-schema-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-schema-editor/playwright.spec.py -v
make ui-doc
```
