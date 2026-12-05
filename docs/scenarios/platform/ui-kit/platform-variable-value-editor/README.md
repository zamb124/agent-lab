# Редактор значения переменной

Значение переменной редактируется с учётом её типа: текст, число, секрет — форма сама подстраивается.

**Component:** `platform-variable-value-editor`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-variable-value-editor--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-variable-value-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-variable-value-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-variable-value-editor/playwright.spec.py -v
make ui-doc
```
