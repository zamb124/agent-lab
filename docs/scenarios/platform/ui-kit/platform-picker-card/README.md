# Карточка выбора

Когда нужно выбрать один вариант из нескольких — например, тариф или шаблон — варианты показаны наглядными карточками.

**Component:** `platform-picker-card`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-picker-card--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-picker-card--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-picker-card/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-picker-card/playwright.spec.py -v
make ui-doc
```
