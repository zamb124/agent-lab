# Графики и диаграммы

Показатели бизнеса наглядно: графики продаж, столбики заказов, динамика по дням. Наведите курсор — увидите точные цифры.

**Component:** `platform-echarts-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-echarts-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-echarts-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-echarts-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-echarts-host/playwright.spec.py -v
make ui-doc
```
