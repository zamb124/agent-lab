# Выбор даты

Удобный выбор даты и времени: календарик открывается рядом с полем, можно вписать и вручную.

**Component:** `platform-date-picker`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-date-picker--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-date-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-date-picker/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-date-picker/playwright.spec.py -v
make ui-doc
```
