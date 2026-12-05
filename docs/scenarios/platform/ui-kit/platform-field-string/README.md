# Текстовое поле

Обычное однострочное поле ввода — имя, название, короткий текст.

**Component:** `platform-field-string`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field-string--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field-string--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-string/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-string/playwright.spec.py -v
make ui-doc
```
