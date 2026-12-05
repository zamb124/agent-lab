# Каркас поля формы

Все поля формы построены на одном каркасе: подпись сверху, поле посередине, подсказка и ошибки снизу. Поэтому любая форма выглядит знакомо.

**Component:** `platform-field-shell`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field-shell--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field-shell--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-shell/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-shell/playwright.spec.py -v
make ui-doc
```
