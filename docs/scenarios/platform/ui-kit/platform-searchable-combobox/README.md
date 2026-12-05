# Выбор с поиском

Длинный список — например, тысяча товаров — не проблема: начните печатать название, и нужный вариант найдётся мгновенно.

**Component:** `platform-searchable-combobox`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-searchable-combobox--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-searchable-combobox--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-searchable-combobox/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-searchable-combobox/playwright.spec.py -v
make ui-doc
```
