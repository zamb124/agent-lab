# Цепочка операций

Для диагностики поддержкой: вся цепочка действий системы по вашему запросу — видно, где и сколько времени занял каждый шаг.

**Component:** `platform-trace-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-trace-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-trace-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-trace-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-trace-viewer/playwright.spec.py -v
make ui-doc
```
