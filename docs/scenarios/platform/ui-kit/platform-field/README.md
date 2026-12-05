# Поле ввода

Все поля форм в платформе единообразны: понятная подпись, подсказка внутри, сообщение об ошибке — формы просто не ошибиться.

**Component:** `platform-field`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
make ui-doc
```
