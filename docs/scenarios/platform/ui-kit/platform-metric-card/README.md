# Карточка показателя

Ключевые цифры бизнеса — заявки, продажи, остатки — на крупных карточках с динамикой. Одно движение глаз — и картина ясна.

**Component:** `platform-metric-card`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-metric-card--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-metric-card--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-metric-card/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-metric-card/playwright.spec.py -v
make ui-doc
```
