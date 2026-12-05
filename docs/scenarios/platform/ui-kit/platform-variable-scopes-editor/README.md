# Области переменных

Настройка, где действует переменная: во всей компании или только в одном разделе.

**Component:** `platform-variable-scopes-editor`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-variable-scopes-editor--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-variable-scopes-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-variable-scopes-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-variable-scopes-editor/playwright.spec.py -v
make ui-doc
```
