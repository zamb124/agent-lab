# Поле выбора из списка

Когда вариантов немного и они фиксированы — статус, тип, категория — выбирайте из аккуратного выпадающего списка.

**Component:** `platform-field-enum`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field-enum--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field-enum--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-enum/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-enum/playwright.spec.py -v
make ui-doc
```
