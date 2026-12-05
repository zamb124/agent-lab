# Редактор структуры

Настройка полей своих сущностей: какие поля есть у клиента или товара, какого они типа — всё редактируется наглядно.

**Component:** `platform-schema-editor`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-schema-editor--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-schema-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-schema-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-schema-editor/playwright.spec.py -v
make ui-doc
```
