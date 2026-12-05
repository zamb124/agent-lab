# Поле связей

Поле для привязки связанных объектов — например, документов к сделке: показывает, что уже связано, и позволяет добавить.

**Component:** `platform-field-external-refs`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field-external-refs--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field-external-refs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-external-refs/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-external-refs/playwright.spec.py -v
make ui-doc
```
