# Графики и диаграммы

Показатели бизнеса наглядно: графики продаж, столбики заказов, динамика по дням. Наведите курсор — увидите точные цифры.

**Component:** `platform-echarts-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-echarts-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-echarts-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-echarts-host/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-echarts-host/playwright.spec.py -v
make ui-doc
```
