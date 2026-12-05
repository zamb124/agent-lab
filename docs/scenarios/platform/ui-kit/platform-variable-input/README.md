# Поле с переменными

В текст можно вставлять переменные — например, имя клиента подставится само. Поле подсказывает доступные переменные.

**Component:** `platform-variable-input`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-variable-input--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-variable-input--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-variable-input/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-variable-input/playwright.spec.py -v
make ui-doc
```
