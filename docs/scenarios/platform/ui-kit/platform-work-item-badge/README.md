# Значок задачи

Компактный значок статуса задачи: в работе, сделано, ждёт — цвет и текст понятны с первого взгляда.

**Component:** `platform-work-item-badge`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-work-item-badge--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-work-item-badge--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-work-item-badge/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-work-item-badge/playwright.spec.py -v
make ui-doc
```
