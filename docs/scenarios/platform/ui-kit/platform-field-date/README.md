# Поле даты

Поле с удобным выбором даты из календарика — не нужно запоминать формат.

**Component:** `platform-field-date`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field-date--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field-date--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-date/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-date/playwright.spec.py -v
make ui-doc
```
