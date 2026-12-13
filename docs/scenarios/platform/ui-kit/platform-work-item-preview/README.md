# Превью задачи

Наведите на упоминание задачи — увидите её суть во всплывающей карточке, не открывая.

**Component:** `platform-work-item-preview`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-work-item-preview--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-work-item-preview--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-preview/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-preview/playwright.spec.py -v
make ui-doc
```
