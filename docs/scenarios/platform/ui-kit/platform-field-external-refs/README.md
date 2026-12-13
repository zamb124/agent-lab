# Поле связей

Поле для привязки связанных объектов — например, документов к сделке: показывает, что уже связано, и позволяет добавить.

**Component:** `platform-field-external-refs`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-field-external-refs--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-field-external-refs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-external-refs/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-external-refs/playwright.spec.py -v
make ui-doc
```
