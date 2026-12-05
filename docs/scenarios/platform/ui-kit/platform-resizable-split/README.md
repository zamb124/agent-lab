# Разделённая панель

Экран делится на две части — например, список слева и документ справа. Границу можно тянуть мышью, настраивая под себя.

**Component:** `platform-resizable-split`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-resizable-split--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-resizable-split--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-resizable-split/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-resizable-split/playwright.spec.py -v
make ui-doc
```
